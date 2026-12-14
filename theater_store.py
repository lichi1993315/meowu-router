"""LLM calls kept for review: the little theater, players chatting with cats and residents, background writing.

The router writes every /chat/completions call to OUTPUT_DIR/<user>/<time>-<id>.jsonl (a request line, then a response
line) and the retention job archives those after 30 days. `ingest` copies the calls this board reviews into their own
SQLite file so the board and its labels outlive that window: theater and player chats in full, background writing
(diaries, memories, reflection, cats acting alone) as a sample (`ai_kinds.BACKGROUND_PERCENT`). Each call has an area
(`theater` / `chat` / `background`); `ai_kinds` reads the non-theater ones. Labels live in their own tables:
re-ingesting never touches them.
"""
import hashlib
import json
import math
import os
import re
import sqlite3
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ai_kinds
import catgen_chars

UTC = timezone.utc
# Unity's LlmTokenPricing (USD per million tokens, checked 2026-09-15); models not listed have no cost.
PRICES = {
    "gemini-3.5-flash-lite": {"input": 0.30, "cached": 0.03, "output": 2.50},
    "gemini-3.1-flash-lite": {"input": 0.25, "cached": 0.025, "output": 1.50},
}
USD_TO_CNY = float(os.getenv("THEATER_USD_TO_CNY", "7.25"))
# A request with no response after this long is kept as an unanswered call.
PENDING_SECONDS = 600
# Raise when `classify` / `build_call` change: the next ingest re-reads every log once.
CLASSIFIER = 5

THEATER_KINDS = {
    "live": "双猫小剧场", "recap": "今日汇报", "guess": "猜猜是哪个词",
    "writer": "编剧", "polish": "台词润色", "director": "演出导演", "impression": "演后印象",
}
KINDS = {**THEATER_KINDS, **ai_kinds.KINDS}
AREAS = {"theater": "小剧场", "chat": "玩家对话", "background": "后台生成"}
TAGS = ("人设跑偏", "台词生硬", "逻辑不通", "重复", "与梗概不符", "导演用错动作", "格式错误", "不当内容")
TAGS_BY_AREA = {"theater": TAGS, "chat": ai_kinds.CHAT_TAGS, "background": ai_kinds.BACKGROUND_TAGS}
# Added after the first release; `connect` adds them to an older database.
NEW_COLUMNS = {"area": "TEXT NOT NULL DEFAULT 'theater'", "speaker": "TEXT NOT NULL DEFAULT ''",
               "player_name": "TEXT NOT NULL DEFAULT ''", "player_text": "TEXT NOT NULL DEFAULT ''",
               "reply_text": "TEXT NOT NULL DEFAULT ''", "keyword": "TEXT NOT NULL DEFAULT ''",
               "words": "TEXT NOT NULL DEFAULT '[]'", "flags": "TEXT NOT NULL DEFAULT '[]'"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, at TEXT NOT NULL, user_id TEXT NOT NULL,
    kind TEXT NOT NULL, version TEXT NOT NULL, prompt_key TEXT NOT NULL, model TEXT NOT NULL,
    client TEXT NOT NULL, platform TEXT NOT NULL, dev INTEGER NOT NULL, session_id TEXT NOT NULL,
    request_id TEXT NOT NULL, title TEXT NOT NULL, snippet TEXT NOT NULL,
    status INTEGER, duration_ms REAL, finish TEXT NOT NULL, error TEXT NOT NULL,
    input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER, cost_cny REAL,
    request TEXT NOT NULL, response TEXT NOT NULL, output TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS calls_at ON calls(at);
CREATE INDEX IF NOT EXISTS calls_kind ON calls(kind, version);
CREATE INDEX IF NOT EXISTS calls_user ON calls(user_id);
CREATE TABLE IF NOT EXISTS seen (path TEXT PRIMARY KEY, size INTEGER NOT NULL, theater INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS labels (
    call_id TEXT PRIMARY KEY REFERENCES calls(id), verdict TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '', by TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS line_labels (
    call_id TEXT NOT NULL REFERENCES calls(id), line INTEGER NOT NULL, tags TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '', by TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (call_id, line));
CREATE TABLE IF NOT EXISTS label_history (
    call_id TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_names (
    user_id TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def remember_user_name(db, user_id, name, at):
    """记录 user_id 对应的最新真实玩家昵称，供小剧场/后台/列表/筛选统一兜底展示。"""
    uid = str(user_id or "").strip()
    nm = ai_kinds._clean_player_name(name)
    if not uid or uid == "anonymous_user" or not nm:
        return
    db.execute(
        "INSERT INTO user_names (user_id, name, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, updated_at = excluded.updated_at"
        " WHERE excluded.updated_at >= user_names.updated_at",
        (uid, nm, at or ""),
    )


def connect(path=None):
    db = sqlite3.connect(path or os.getenv("THEATER_DB", "/app/data/theater_monitor.sqlite3"), timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    have = {r[1] for r in db.execute("PRAGMA table_info(calls)")}
    for name, decl in NEW_COLUMNS.items():
        if name not in have:
            db.execute(f"ALTER TABLE calls ADD COLUMN {name} {decl}")
    # 为 labels 表平滑补充 starred 列（标记选入 RSI 黄金回归集的样本）
    label_cols = {r[1] for r in db.execute("PRAGMA table_info(labels)")}
    if "starred" not in label_cols:
        db.execute("ALTER TABLE labels ADD COLUMN starred INTEGER NOT NULL DEFAULT 0")
    db.execute("CREATE INDEX IF NOT EXISTS calls_area ON calls(area, at)")
    db.commit()
    return db


def _pack(value):
    """A stored JSON document, compressed: prompts run to tens of kilobytes."""
    return zlib.compress(json.dumps(value, ensure_ascii=False).encode(), 6)


def _unpack(stored):
    if not stored:
        return None
    if isinstance(stored, bytes):
        stored = zlib.decompress(stored).decode()
    return json.loads(stored)


def _strip_signatures(value):
    """Drop Gemini's opaque thought signatures and empty Vertex fields (often longer than the answer)."""
    if isinstance(value, dict):
        return {k: _strip_signatures(v) for k, v in value.items()
                if k not in ("provider_specific_fields", "thinking_blocks") and not k.startswith("vertex_ai_")}
    if isinstance(value, list):
        return [_strip_signatures(v) for v in value]
    if isinstance(value, str) and "__thought__" in value:
        return value.split("__thought__", 1)[0]
    return value


# ---------- what a call is ----------

def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def prompt_text(body):
    return "\n\n".join(_text(m.get("content")) for m in body.get("messages") or [] if isinstance(m, dict))


def classify(body):
    """(kind, version) of a theater request body, or None for anything else.

    Unity sends `prompt_cache_key` with the Lumina prompt source commit (`lumina-live:<sha>`); Lumina's desktop build
    `meowu-island-theater:v<n>:<part>`; other callers are told apart by the prompt's opening line and have no version.
    """
    if not isinstance(body, dict):
        return None
    key = str(body.get("prompt_cache_key") or "")
    # 兼容新语义版本格式 lumina-live:v1-5d02a1c8 与旧纯 Git SHA 格式 lumina-live:1f1c6fd9cedb
    m = re.search(r"lumina-(live|recap|guess)[:-](v\d+-[0-9a-f]{7,16}|[0-9a-f]{7,40})", key)
    if m:
        ver = m.group(2)
        return m.group(1), (ver[:20] if ver.startswith("v") else ver[:12])
    m = re.search(r"meowu-island-theater:(v\d+):(live|recap|guess)", key)
    if m:
        return m.group(2), m.group(1)
    m = re.search(r"pair-impression-(v\d+)", key)
    if m:
        return "impression", m.group(1)  # after a skit, what the two now think of each other
    if key:
        return None  # another feature that names its own prompt
    head = prompt_text(body)[:60]
    if "小剧场" not in head:
        return None
    for word, kind in (("演出导演", "director"), ("台词润色", "polish"), ("今日汇报", "recap"), ("编剧", "writer")):
        if word in head:
            return kind, ""
    return "writer", ""


def classify_call(body, path=""):
    """(area, kind, version) of a call this board keeps, or None."""
    theater = classify(body)
    if theater:
        return ("theater", *theater)
    return ai_kinds.classify(body, path)


def roles_of(prompt):
    """{role: name} of the cast written in the prompt (`## A：豆包（猫…` or `- A：小黑（猫…`)."""
    out = {}
    for role, name in re.findall(r"^(?:#+\s*|-\s*)([A-E])[：:]\s*([^（(\n]+)", prompt, re.M):
        out.setdefault(role, name.strip())
    return out


def title_of(kind, prompt):
    pair = re.search(r'\{"a":"([^"]+)","b":"([^"]+)"', prompt)
    if kind == "impression" and pair:
        return f"{pair.group(1)} × {pair.group(2)}"
    names = list(dict.fromkeys(roles_of(prompt).values()))
    skeleton = re.search(r"^#\s*故事骨架[：:]\s*(?:\S+\s+)?(.+)$", prompt, re.M)
    if not names:
        m = re.search(r"^-\s*名字：(.+)$", prompt, re.M)
        names = [m.group(1).strip()] if m else []
    who = " × ".join(names)
    head = skeleton.group(1).strip() if skeleton else ""
    return " · ".join(x for x in (head, who) if x) or KINDS.get(kind, kind)


def parse_output(response):
    """(output object or None, raw text, finish reason, parse error) of a chat completion."""
    if not isinstance(response, dict):
        return None, "", "", ""
    choice = (response.get("choices") or [{}])[0] or {}
    message = choice.get("message") or {}
    calls = message.get("tool_calls") or []
    raw = (calls[0].get("function") or {}).get("arguments", "") if calls else _text(message.get("content"))
    raw = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    stripped = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw)
    try:
        return json.loads(stripped), raw, choice.get("finish_reason") or "", ""
    except (ValueError, TypeError):
        return None, raw, choice.get("finish_reason") or "", "输出不是可解析的 JSON" if raw.strip() else "没有输出"


def spoken_lines(output):
    """The said lines of a skit or recap: [{who, text}], in order."""
    if not isinstance(output, dict):
        return []
    out = []
    for key in ("lines", "books", "close", "edits"):
        for line in output.get(key) or []:
            if isinstance(line, dict):
                text = line.get("text") or line.get("say") or line.get("line") or ""
                if text:
                    out.append({"who": str(line.get("who") or line.get("role") or ""), "text": str(text),
                                "part": key, **({"index": line["index"]} if "index" in line else {})})
    return out


def usage_of(response):
    usage = (response or {}).get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0
    return usage.get("prompt_tokens"), cached, usage.get("completion_tokens")


def cost_cny(model, input_tokens, cached, output_tokens):
    rate = PRICES.get(model or "")
    if not rate or input_tokens is None or output_tokens is None:
        return None
    usd = ((input_tokens - cached) * rate["input"] + cached * rate["cached"] + output_tokens * rate["output"]) / 1e6
    return round(usd * USD_TO_CNY, 6)


def _utc_iso(stamp):
    # The router stamps with the container's naive local clock, which is UTC.
    try:
        return datetime.fromisoformat(stamp).replace(tzinfo=UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return datetime.now(UTC).isoformat(timespec="seconds")


def call_id(path):
    return hashlib.sha1(path.encode()).hexdigest()[:16]



# 小剧场台词硬伤检测正则：句末合法收尾标点、未替换占位符泄漏、睡眠动作集合
_END_PUNCT_RE = re.compile(r'[。！？!?～~…—…」』”"\']$')
_PF_LEAK_RE = re.compile(r"</?[a-z_]+[^<>]*>|tool_call|```|@@PF_[A-Z0-9_]+@@", re.I)
_SLEEP_ACTS = {"doze", "sleep"}


def _absent_slot_words(prompt):
    """提取提示词『# 必须用上的素材』中属于角色/不在场槽位的名字列表（用于检测 TH-RSI-001 撞名）。"""
    out = []
    section = re.search(r"#\s*必须用上的素材[^\n]*\n([\s\S]*?)(?:\n#\s|\Z)", prompt or "")
    if not section:
        return out
    for line in section.group(1).splitlines():
        m = re.match(r"\s*-\s*([^「\n]*)[：:]\s*「([^」\n]{1,40})」", line)
        if m and ("角色" in m.group(1) or "不在场" in m.group(1)):
            out.append(m.group(2).strip())
    return out


def theater_flags_of(kind, prompt, output, lines, required_words):
    """计算小剧场调用的自动硬伤标记列表（对应客户端 Validate 隐性拒稿与显眼演出错误）。"""
    found = set()
    roles = roles_of(prompt or "")
    on_stage = {v for v in roles.values() if v}

    # 1. 不在场角色槽抽到了台上本猫（TH-RSI-001）
    for w in _absent_slot_words(prompt):
        if w in on_stage:
            found.add("actor_collision")

    if not isinstance(output, dict):
        return [f for f in ai_kinds.THEATER_FLAG_KEYS if f in found]

    # 2. 空台词或双猫小剧场少于 2 个角色开口
    if kind in ("live", "writer"):
        raw_lines = output.get("lines") if isinstance(output.get("lines"), list) else []
        speakers = {l.get("who") for l in raw_lines if isinstance(l, dict) and l.get("who")}
        if len(raw_lines) < 2 or len(speakers) < 2 or any(not str((l or {}).get("say") or "").strip() for l in raw_lines):
            found.add("empty")
    elif kind not in ("director", "impression"):
        if not lines:
            found.add("empty")

    # 3. 必用岛屿词/话题词漏写（Unity TheaterLivePrompt.Validate 会静默拒稿退回固定剧本库）
    if kind in ("live", "writer") and required_words and lines:
        dialogue = "\n".join(l["text"] for l in lines)
        if any(w and w not in dialogue for w in required_words):
            found.add("missing_word")

    # 4. 逐句检查括号舞台说明、格式泄漏、Emoji、超长、缺句末标点、说话时打瞌睡
    segments = output.get("segments") if isinstance(output.get("segments"), list) else []
    raw_lines = output.get("lines") if isinstance(output.get("lines"), list) else []
    for idx, l in enumerate(lines, start=1):
        t = l["text"].strip()
        if not t:
            found.add("empty")
            continue
        if ai_kinds._BRACKET.search(t):
            found.add("bracket")
        if _PF_LEAK_RE.search(t):
            found.add("leak")
        if ai_kinds._EMOJI.search(t):
            found.add("emoji")
        # 剥离 recap 合法的 {coins} 等占位符再按中英文规则算可见长度
        stripped_t = re.sub(r"\{[A-Za-z_]\w*\}", "", t)
        if ai_kinds.visible_length(stripped_t) > (30 if kind == "recap" else 80):
            found.add("long")
        if not _END_PUNCT_RE.search(t):
            found.add("missing_punct")
        # 检查本句或对应分镜段里发言人是否被排成睡眠动作
        if idx <= len(raw_lines) and isinstance(raw_lines[idx - 1], dict):
            if raw_lines[idx - 1].get("do") in _SLEEP_ACTS:
                found.add("sleep_talk")
        who = l.get("who") or ""
        if who and segments:
            for seg in segments:
                if isinstance(seg, dict) and (seg.get("from") or 0) <= idx <= (seg.get("to") or 0):
                    act = ((seg.get("actors") or {}).get(who) or {}).get("do")
                    if act in _SLEEP_ACTS:
                        found.add("sleep_talk")

    return [f for f in ai_kinds.THEATER_FLAG_KEYS if f in found]


def build_call(path, request, response):
    """The row for one logged call (response may be None: unanswered)."""
    body = request.get("body") if isinstance(request.get("body"), dict) else {}
    area, kind, version = classify_call(body, path)
    headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
    prompt = prompt_text(body)
    resp_body = (response or {}).get("body")
    output, raw, finish, parse_error = parse_output(resp_body)
    status = (response or {}).get("status_code")
    model = (resp_body or {}).get("model") if isinstance(resp_body, dict) else None
    model = model or body.get("model") or ""
    input_tokens, cached, output_tokens = usage_of(resp_body if isinstance(resp_body, dict) else None)
    if response is None:
        error = "没有收到响应"
    elif status and status != 200:
        detail = resp_body.get("error") if isinstance(resp_body, dict) else resp_body
        error = f"HTTP {status}：{json.dumps(detail, ensure_ascii=False)[:300] if detail else ''}"
    elif finish == "length":
        error = "输出被截断（max_tokens）"
    elif area == "theater":
        error = parse_error
    else:  # chats answer in plain text or tool calls, not one JSON document
        error = "" if raw.strip() or ai_kinds.tool_calls(resp_body if isinstance(resp_body, dict) else None) else "没有输出"
    user = str(request.get("user_id") or "anonymous_user")
    agent = headers.get("user-agent", "")
    client = headers.get("x-client-version") or ("node" if agent.startswith("node") else agent[:40])
    dev = headers.get("x-is-development-build") == "true" or user == "anonymous_user" or "dev" in client
    lines = spoken_lines(output)
    first_segment = ((output or {}).get("segments") or [{}])[0] if isinstance(output, dict) else {}
    snippet = (output or {}).get("banner") if isinstance(output, dict) else ""
    snippet = snippet or (lines[0]["text"] if lines else "") or (first_segment or {}).get("staging") or ""
    snippet = str(snippet or (raw[:80] if not output else ""))[:120]
    request_keep = {k: v for k, v in body.items() if k not in ("api_key",)}
    extra = {"speaker": "", "player_name": "", "player_text": "", "reply_text": "", "keyword": "", "words": [], "flags": []}
    if area == "theater":
        extra["keyword"], extra["words"] = ai_kinds.theater_words(prompt)
        req_words = list(dict.fromkeys(([extra["keyword"]] if extra["keyword"] and kind == "live" else []) + extra["words"]))
        if response is not None and status in (None, 200) and not parse_error:
            extra["flags"] = theater_flags_of(kind, prompt, output, lines, req_words)
        extra["player_name"] = ai_kinds.player_name_of(kind, body)
        title = title_of(kind, prompt)
    else:
        pieces, _ = ai_kinds.reply_of(kind, resp_body if isinstance(resp_body, dict) else None, body)
        extra["speaker"] = ai_kinds.speaker_of(kind, body)
        extra["player_name"], extra["player_text"] = ai_kinds.player_said(kind, body)
        extra["reply_text"] = "\n".join((f"{p['who']}：" if p["who"] else "") + p["text"] for p in pieces)[:2000]
        if response is not None and status in (None, 200):
            extra["flags"] = ai_kinds.flags_of(kind, pieces)
        title = extra["speaker"] or KINDS.get(kind, kind)
        if area == "background":
            pieces = [{"text": ai_kinds.readable_snippet(resp_body if isinstance(resp_body, dict) else None) or raw[:80]}]
        snippet = (pieces[0]["text"] if pieces else raw[:80])[:120]
    extra["words"] = json.dumps(extra["words"], ensure_ascii=False)
    extra["flags"] = json.dumps(extra["flags"], ensure_ascii=False)
    return {
        "id": call_id(path), "path": path, "at": _utc_iso(request.get("timestamp")), "user_id": user,
        "kind": kind, "version": version, "prompt_key": str(body.get("prompt_cache_key") or ""), "model": model,
        "client": client, "platform": headers.get("x-client-platform", ""), "dev": int(dev),
        "session_id": headers.get("x-session-id", ""), "request_id": headers.get("x-llm-request-id", ""),
        "area": area, "title": title, "snippet": snippet, **extra,
        "status": status, "duration_ms": (response or {}).get("duration_ms"), "finish": finish, "error": error,
        "input_tokens": input_tokens, "cached_tokens": cached, "output_tokens": output_tokens,
        "cost_cny": cost_cny(model, input_tokens, cached, output_tokens),
        "request": _pack(request_keep),
        "response": _pack(_strip_signatures(resp_body)) if resp_body is not None else "",
        "output": json.dumps(output, ensure_ascii=False) if output is not None else raw,
    }


# ---------- ingest ----------

def _read(file):
    records = {}
    with open(file, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("type") in ("request", "response"):
                records.setdefault(r["type"], r)
    return records


def ingest(db, output_dir=None, now=None):
    """Copy new theater calls from the router's logs; returns how many were added or updated."""
    root = Path(output_dir or os.getenv("OUTPUT_DIR", "/app/output"))
    now = now or time.time()
    version = db.execute("SELECT value FROM meta WHERE key = 'classifier'").fetchone()
    if version is None or version[0] != str(CLASSIFIER):
        db.execute("DELETE FROM seen")
        db.execute("INSERT OR REPLACE INTO meta VALUES ('classifier', ?)", (str(CLASSIFIER),))
    seen = {r["path"]: r["size"] for r in db.execute("SELECT path, size FROM seen")}
    added = 0
    for user_dir in root.iterdir() if root.is_dir() else []:
        if not user_dir.is_dir() or user_dir.name in ("error_logs",):
            continue
        for entry in os.scandir(user_dir):
            if not entry.is_file() or not entry.name.endswith(".jsonl") or entry.name.startswith("session-"):
                continue
            rel = f"{user_dir.name}/{entry.name}"
            st = entry.stat()
            if seen.get(rel) == st.st_size:
                continue
            try:
                records = _read(entry.path)
            except OSError:
                continue
            request = records.get("request")
            body = (request or {}).get("body")
            theater = request is not None and classify_call(body, rel) is not None
            response = records.get("response")
            if theater and response is None and now - st.st_mtime < PENDING_SECONDS:
                continue  # still waiting for the answer: look again next round
            if theater:
                row = build_call(rel, request, response)
                cols = ",".join(row)
                db.execute(f"INSERT OR REPLACE INTO calls ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
                remember_user_name(db, row["user_id"], row["player_name"], row["at"])
                added += 1
            else:  # no longer counted as theater (the classifier changed): drop it unless someone labelled it
                db.execute("DELETE FROM calls WHERE path = ? AND id NOT IN (SELECT call_id FROM labels)"
                           " AND id NOT IN (SELECT call_id FROM line_labels)", (rel,))
            db.execute("INSERT OR REPLACE INTO seen (path, size, theater) VALUES (?,?,?)", (rel, st.st_size, int(theater)))
    db.commit()
    return added


# ---------- reading ----------

LIST_COLUMNS = ("id, at, user_id, area, kind, version, model, client, platform, dev, title, snippet, status, duration_ms,"
                " error, input_tokens, cached_tokens, output_tokens, cost_cny, speaker, player_name, player_text,"
                " reply_text, keyword, words, flags")


def _filters(q):
    where, args = [], []
    if q.get("date"):
        start = datetime.fromisoformat(q["date"]).replace(tzinfo=timezone(timedelta(hours=8)))
        where.append("c.at >= ? AND c.at < ?")
        args += [start.astimezone(UTC).isoformat(timespec="seconds"),
                 (start + timedelta(days=1)).astimezone(UTC).isoformat(timespec="seconds")]
    for key in ("area", "kind", "version", "client", "user_id", "keyword"):
        if q.get(key):
            where.append(f"c.{key} = ?")
            args.append(q[key])
    if q.get("dev") in ("0", "1"):
        where.append("c.dev = ?")
        args.append(int(q["dev"]))
    if q.get("error") == "1":
        where.append("c.error != ''")
    if q.get("said") == "1":  # only what the player said something in: drops openers nobody answered, cats acting alone
        where.append("c.player_text != ''")
    flag = q.get("flag")
    if flag == "any":
        where.append("c.flags != '[]'")
    elif flag in ai_kinds.FLAG_NAMES:
        where.append("c.flags LIKE ?")
        args.append(f'%"{flag}"%')
    verdict = q.get("verdict")
    if verdict == "todo":
        where.append("COALESCE(l.verdict, '') = ''")
    elif verdict == "starred":
        where.append("COALESCE(l.starred, 0) = 1")
    elif verdict in ("good", "bad"):
        where.append("l.verdict = ?")
        args.append(verdict)
    if q.get("q"):
        like = "%" + q["q"].replace("%", "") + "%"
        cols = ("user_id", "title", "client", "snippet", "player_name", "player_text", "reply_text", "keyword", "words")
        where.append("(" + " OR ".join(f"c.{c} LIKE ?" for c in cols) + " OR COALESCE(un.name, '') LIKE ?)")
        args += [like] * (len(cols) + 1)
    return (" WHERE " + " AND ".join(where)) if where else "", args


def _row(r):
    out = dict(r)
    for key in ("words", "flags"):
        if key in out:
            out[key] = json.loads(out[key] or "[]")
    return out


def list_calls(db, q, limit=200):
    where, args = _filters(q)
    # 用 user_names 兜底每条调用的玩家真实昵称（即使单次调用未含玩家名也能显示）
    cols = ", ".join(
        "COALESCE(NULLIF(c.player_name, ''), un.name, '') player_name" if c.strip() == "player_name" else "c." + c.strip()
        for c in LIST_COLUMNS.split(",")
    )
    join = " FROM calls c LEFT JOIN labels l ON l.call_id = c.id LEFT JOIN user_names un ON un.user_id = c.user_id"
    rows = db.execute(f"SELECT {cols}, COALESCE(l.verdict,'') verdict, COALESCE(l.starred,0) starred{join}"
                      f"{where} ORDER BY c.at DESC LIMIT ?", args + [limit]).fetchall()
    total = db.execute(f"SELECT COUNT(*), COALESCE(SUM(c.cost_cny),0){join}{where}",
                       args).fetchone()
    out = {"items": [_row(r) for r in rows], "total": total[0], "cost_cny": total[1]}
    if q.get("user_id"):
        ur = db.execute("SELECT name FROM user_names WHERE user_id = ?", (q["user_id"],)).fetchone()
        out["user_name"] = ur["name"] if ur else ""
    return out


# A player's chat "session": one game launch (the client's X-Session-ID), cut again where the player went quiet for
# longer than this. Calls without a session id are cut by the gap alone.
SESSION_GAP = timedelta(minutes=int(os.getenv("THEATER_SESSION_GAP_MINUTES", "15")))
SESSION_SPAN = timedelta(hours=12)  # how far around the listed calls to look for the rest of their sessions


def _sessions_of(rows):
    """Cut one player's chat calls (any order) into sessions: lists of rows, each in time order."""
    by_key, out = {}, []
    for r in sorted(rows, key=lambda r: r["at"]):
        by_key.setdefault((r["user_id"], r["session_id"]), []).append(r)
    for calls in by_key.values():
        cur, last = [], None
        for r in calls:
            at = datetime.fromisoformat(r["at"])
            if cur and at - last > SESSION_GAP:
                out.append(cur)
                cur = []
            cur.append(r)
            last = at
        out.append(cur)
    return sorted(out, key=lambda s: s[0]["at"])


def _chat_rows(db, user_ids, lo, hi, cols):
    """Every chat call of these players between lo and hi (ISO, UTC), filters ignored: sessions are cut on all of them."""
    out = []
    ids = list(user_ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        out += db.execute(
            f"SELECT {cols} FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
            f" LEFT JOIN user_names un ON un.user_id = c.user_id WHERE c.area = 'chat' AND c.at >= ? AND c.at <= ?"
            f" AND c.user_id IN ({','.join('?' * len(part))})", [lo, hi] + part).fetchall()
    return out


_SESSION_COLS = ("c.id, c.at, c.user_id, c.session_id, c.speaker, c.kind, c.version, c.dev, c.error, c.cost_cny, c.flags,"
                 " c.player_text, COALESCE(NULLIF(c.player_name, ''), un.name, '') player_name,"
                 " COALESCE(l.verdict, '') verdict, CASE WHEN c.kind = 'resident' THEN c.output ELSE '' END output")

# Where a player message came from. The client does not send it, so it is read off the words, as the Unity client
# (Residents/Chat, ResidentTalkChat, CatTalk presets) writes them: a resident's 👍 sends one of THUMBS, 👎 shows a local
# roast and then the two AFTER_DISLIKE bubbles, and the two AI bubbles are the previous reply's quickReplies; a cat's
# 「你好」 button sends CAT_HELLO, the preset list CAT_PRESETS. Anything else was typed (so a typed 「你好」 reads as the button).
THUMBS = frozenset(("绝了！", "妙啊！", "哈哈太对了！", "说得好！"))
AFTER_DISLIKE = frozenset(("聊聊你最近在迷什么", "说说岛上的新鲜事"))
CAT_HELLO = "你好"
CAT_PRESETS = frozenset(("今天有没有捉小虫子呀？", "你好！", "你这小爪子怎么这么柔软呀～", "小猫咪!饿不饿呀!喂你吃鱼好不好?",
                         "小猫咪在做什么呀?", "小猫咪眼睛亮晶晶的，真好看～", "要不要一起钓鱼?", "蹭蹭我是在撒娇吗？真乖～",
                         "过来让我抱抱嘛~"))
SOURCES = {"typed": "打字", "quick1": "选项 1", "quick2": "选项 2", "thumb": "点赞", "dislike": "点踩后选项",
           "hello": "你好按钮", "preset": "预设"}
SOURCE_GROUPS = {"resident": ("quick1", "quick2", "thumb", "dislike", "typed"), "cat": ("hello", "preset", "typed")}
# A resident's opener is fetched when the player walks up and only shown if they pick 聊天; it counts as taken up when
# the player's next words to that resident come within this long, before that resident opens again.
OPEN_WINDOW = timedelta(minutes=10)
# Words typed or tapped in the chat bar go to no cat in particular: up to two cats nearby answer, each with its own fast
# reply. The same words to another cat within this long are that one message again (marked `echo`, counted once).
ECHO_WINDOW = timedelta(minutes=2)


def _is_open(r):
    return r["kind"] == "resident" and str(r["version"]).endswith(":open")


def chat_marks(rows):
    """{call id: {"source": …, "echo"?: True} | {"opener": "taken" | "missed"}} for one player's chat calls (any order):
    where each player message came from (see SOURCES), whether it is one already counted (see ECHO_WINDOW), and whether
    each resident opener was answered (see OPEN_WINDOW)."""
    rows = sorted(rows, key=lambda r: r["at"])
    marks, quick, said = {}, {}, {}
    residents = [r for r in rows if r["kind"] == "resident"]
    for i, r in enumerate(residents):
        if _is_open(r):
            nxt = next((x for x in residents[i + 1:] if x["speaker"] == r["speaker"]), None)
            taken = (nxt is not None and not _is_open(nxt)
                     and datetime.fromisoformat(nxt["at"]) - datetime.fromisoformat(r["at"]) <= OPEN_WINDOW)
            marks[r["id"]] = {"opener": "taken" if taken else "missed"}
    for r in rows:
        text = (r["player_text"] or "").strip()
        if r["kind"] == "resident":
            if text:
                offered = quick.get(r["speaker"], [])
                source = ("thumb" if text in THUMBS else "quick1" if offered[:1] == [text]
                          else "quick2" if offered[1:2] == [text] else "dislike" if text in AFTER_DISLIKE else "typed")
                marks[r["id"]] = {"source": source}
            try:
                out = json.loads(r["output"] or "{}")
            except ValueError:
                out = {}
            if isinstance(out, dict) and out.get("quickReplies"):
                quick[r["speaker"]] = [str(q).strip() for q in out["quickReplies"]]
        elif r["kind"] in ("cat_reply", "station") and text:
            source = "typed" if r["kind"] == "station" else "hello" if text == CAT_HELLO else (
                "preset" if text in CAT_PRESETS else "typed")
            at = datetime.fromisoformat(r["at"])
            seen = said.get(text)
            if seen and at - seen[0] <= ECHO_WINDOW and r["speaker"] not in seen[1]:
                seen[1].add(r["speaker"])
                marks[r["id"]] = {"source": source, "echo": True}
            else:
                said[text] = (at, {r["speaker"]})
                marks[r["id"]] = {"source": source}
    return marks


def _iso(at):
    return at.astimezone(UTC).isoformat(timespec="seconds")


def list_sessions(db, q, limit=20000):
    """Player chats grouped player → session, newest first. Filters pick the calls; a session is listed when any of its
    calls match, and the counts say how many matched and how many it has in all."""
    where, args = _filters({**q, "area": "chat"})
    hits = db.execute(
        f"SELECT c.id, c.at, c.user_id FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
        f" LEFT JOIN user_names un ON un.user_id = c.user_id{where} ORDER BY c.at DESC LIMIT ?", args + [limit]).fetchall()
    total = db.execute(f"SELECT COUNT(*), COALESCE(SUM(c.cost_cny),0) FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
                       f" LEFT JOIN user_names un ON un.user_id = c.user_id{where}", args).fetchone()
    out = {"players": [], "total": total[0], "cost_cny": total[1], "listed": len(hits),
           "gap_minutes": int(SESSION_GAP.total_seconds() // 60)}
    if not hits:
        return out
    matched = {r["id"] for r in hits}
    lo = _iso(datetime.fromisoformat(min(r["at"] for r in hits)) - SESSION_SPAN)
    hi = _iso(datetime.fromisoformat(max(r["at"] for r in hits)) + SESSION_SPAN)
    rows = _chat_rows(db, {r["user_id"] for r in hits}, lo, hi, _SESSION_COLS)
    per_user = {}
    for r in rows:
        per_user.setdefault(r["user_id"], []).append(r)
    # what each resident looked like (catgen_chars): only once the NAS has sent the character list
    ix = catgen_chars.load()
    names = catgen_chars.user_names(db) if ix.records else {}
    ever = catgen_chars.speakers_ever(db, per_user)
    cat_breeds = catgen_chars.breeds_of(db, [sp["id"] for spoken in ever.values() for sp in spoken.values()
                                             if sp["kind"] in catgen_chars.CAT_KINDS])
    for uid, calls in per_user.items():
        sessions = []
        marks = chat_marks(calls)
        for s in _sessions_of(calls):
            mine = [r for r in s if r["id"] in matched]
            if not mine:
                continue
            flags = [json.loads(r["flags"] or "[]") for r in mine]
            speakers, speaker_kind = [], {}
            for r in s:
                if r["speaker"] and r["speaker"] not in speakers:
                    speakers.append(r["speaker"])
                    speaker_kind[r["speaker"]] = r["kind"]
            said = [r["player_text"] for r in s if r["player_text"]]
            sessions.append({
                "id": s[0]["id"], "start": s[0]["at"], "end": s[-1]["at"], "calls": len(s), "n": len(mine),
                "ids": [r["id"] for r in mine], "verdicts": [r["verdict"] for r in mine],
                "todo": sum(1 for r in mine if not r["verdict"]), "good": sum(1 for r in mine if r["verdict"] == "good"),
                "bad": sum(1 for r in mine if r["verdict"] == "bad"), "hurt": sum(1 for f in flags if f),
                "errors": sum(1 for r in mine if r["error"]), "dev": any(r["dev"] for r in s),
                "cost_cny": sum(r["cost_cny"] or 0 for r in mine), "speakers": speakers,
                "first": said[0] if said else "", "last": said[-1] if len(said) > 1 else "",
                "turns": sum(1 for r in s if marks.get(r["id"], {}).get("source") and not marks[r["id"]].get("echo")),
                "missed": sum(1 for r in s if marks.get(r["id"], {}).get("opener") == "missed")})
            cat_call = {}
            for r in s:
                if r["kind"] in catgen_chars.CAT_KINDS and r["speaker"]:
                    cat_call.setdefault(r["speaker"], r["id"])
            if ix.records or cat_call:
                breed = catgen_chars.breeds_of(db, list(cat_call.values()))
                sessions[-1]["looks"] = {n: catgen_chars.resolve(ix, uid, n, speaker_kind[n], s[0]["at"], names,
                                                                 breed.get(cat_call.get(n), ""))
                                         for n in speakers}
        if not sessions:
            continue
        sessions.sort(key=lambda x: x["end"], reverse=True)
        name = next((r["player_name"] for r in sorted(calls, key=lambda r: r["at"], reverse=True) if r["player_name"]), "")
        out["players"].append({
            "user_id": uid, "player_name": name, "last": sessions[0]["end"], "sessions": sessions,
            "cast": catgen_chars.player_cast(ix, uid, ever.get(uid, {}), names, breeds=cat_breeds),
            **{k: sum(s[k] for s in sessions) for k in ("n", "todo", "good", "bad", "hurt", "errors", "cost_cny")}})
    out["players"].sort(key=lambda p: p["last"], reverse=True)
    return out


def session_of(db, call):
    """The session around one chat call: its calls in time order (light rows, all speakers)."""
    at = datetime.fromisoformat(call["at"])
    cols = (_SESSION_COLS + ", c.reply_text")
    rows = db.execute(
        f"SELECT {cols} FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
        f" LEFT JOIN user_names un ON un.user_id = c.user_id WHERE c.area = 'chat' AND c.user_id = ?"
        f" AND c.session_id = ? AND c.at >= ? AND c.at <= ?",
        (call["user_id"], call["session_id"], _iso(at - SESSION_SPAN), _iso(at + SESSION_SPAN))).fetchall()
    for s in _sessions_of(rows):
        if any(r["id"] == call["id"] for r in s):
            return s
    return []


def facets(db, area=None):
    cond, args = ("WHERE area = ?", [area]) if area else ("", [])
    pick = lambda col: [r[0] for r in db.execute(
        f"SELECT {col} FROM calls {cond} GROUP BY {col} ORDER BY MAX(at) DESC LIMIT 50", args)]
    counts = dict(db.execute("SELECT area, COUNT(*) FROM calls GROUP BY area").fetchall())
    return {"areas": [{"id": a, "name": n, "count": counts.get(a, 0)} for a, n in AREAS.items()],
            "kinds": [{"id": k, "name": KINDS.get(k, k)} for k in pick("kind")], "versions": pick("version"),
            "clients": pick("client"), "tags": list(TAGS_BY_AREA.get(area or "theater", TAGS)),
            "tags_by_area": {a: list(t) for a, t in TAGS_BY_AREA.items()},
            "flags": [{"id": f, "name": ai_kinds.FLAG_NAMES[f]} for f in (ai_kinds.THEATER_FLAG_KEYS if (area or "theater") == "theater" else ai_kinds.CHAT_FLAG_KEYS)],
            "background_percent": ai_kinds.BACKGROUND_PERCENT}


def _thread_details(db, thread):
    """What every reply in a thread carried besides its words (mood, topic, bond, quick replies, actions; ai_kinds.reply_of)
    and its time; and, after a resident's reply, what the player did next with that resident (`next`: a SOURCES key of
    their next words to it, "" when that resident spoke again first or the session ended)."""
    ids = [t["id"] for t in thread]
    got = {}
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        for r in db.execute(f"SELECT id, kind, response, duration_ms FROM calls WHERE id IN ({','.join('?' * len(part))})", part):
            try:
                _, extra = ai_kinds.reply_of(r["kind"], _unpack(r["response"]))
            except (ValueError, TypeError, zlib.error):
                extra = {}
            got[r["id"]] = (extra, r["duration_ms"])
    for i, t in enumerate(thread):
        t["extra"], t["duration_ms"] = got.get(t["id"], ({}, None))
        if t["kind"] == "resident":
            nxt = next((x for x in thread[i + 1:] if x["kind"] == "resident" and x.get("speaker") == t.get("speaker")), None)
            t["next"] = nxt.get("source", "") if nxt and nxt.get("player_text") else ""


def get_call(db, ident):
    row = db.execute("SELECT * FROM calls WHERE id = ?", (ident,)).fetchone()
    if row is None:
        return None
    call = _row(row)
    if not call.get("player_name"):
        ur = db.execute("SELECT name FROM user_names WHERE user_id = ?", (call["user_id"],)).fetchone()
        if ur:
            call["player_name"] = ur["name"]
    call["request"], call["response"] = _unpack(call["request"]), _unpack(call["response"])
    try:
        call["output"] = json.loads(call["output"]) if call["output"] else None
        call["output_raw"] = None
    except ValueError:
        call["output_raw"], call["output"] = call["output"], None
    call["kind_name"] = KINDS.get(call["kind"], call["kind"])
    call["area_name"] = AREAS.get(call["area"], call["area"])
    call["flag_names"] = [ai_kinds.FLAG_NAMES.get(f, f) for f in call["flags"]]
    label = db.execute("SELECT verdict, tags, note, by, at, COALESCE(starred, 0) starred FROM labels WHERE call_id = ?", (ident,)).fetchone()
    call["label"] = {**dict(label), "tags": json.loads(label["tags"]), "starred": bool(label["starred"])} if label else None
    call["line_labels"] = [{**dict(r), "tags": json.loads(r["tags"])} for r in db.execute(
        "SELECT line, tags, note, by, at FROM line_labels WHERE call_id = ? ORDER BY line", (ident,))]
    if call["area"] == "theater":
        call["lines"] = spoken_lines(call["output"])
        call["roles"] = roles_of(prompt_text(call["request"] or {}))
        # the other calls of the same play: Unity retries a recap, other callers chain writer → polish → director
        call["siblings"] = [dict(r) for r in db.execute(
            "SELECT id, at, kind, version, error FROM calls WHERE user_id = ? AND id != ? AND title = ?"
            " AND ABS(julianday(at) - julianday(?)) < 2.0/1440 ORDER BY at", (call["user_id"], ident, call["title"], call["at"]))]
        return call
    pieces, extra = ai_kinds.reply_of(call["kind"], call["response"], call["request"])
    call["pieces"], call["reply_extra"] = pieces, extra
    call["lines"] = [{"who": p["who"], "text": p["text"], "part": p["part"]} for p in pieces]
    call["roles"] = {}
    # one player message makes a fast reply and a follow-up: the same words within two minutes
    call["siblings"] = [dict(r) for r in db.execute(
        "SELECT id, at, kind, version, error FROM calls WHERE user_id = ? AND id != ? AND area = 'chat'"
        " AND player_text != '' AND player_text = ? AND ABS(julianday(at) - julianday(?)) < 2.0/1440 ORDER BY at",
        (call["user_id"], ident, call["player_text"], call["at"]))] if call["player_text"] else []
    # the conversation around it: the whole session (every cat and resident this player talked to), see `session_of`
    rows = session_of(db, call) if call["area"] == "chat" else []
    marks = chat_marks(rows)
    thread = []
    for r in rows:
        t = _row(r)
        t.pop("output", None)
        t.update(marks.get(r["id"], {}))
        if t.get("source"):
            t["source_name"] = SOURCES[t["source"]]
        thread.append(t)
    _thread_details(db, thread)
    mine = marks.get(ident, {})
    call.update(mine)
    if mine.get("source"):
        call["source_name"] = SOURCES[mine["source"]]
    call["session"] = {"start": thread[0]["at"], "end": thread[-1]["at"], "calls": len(thread),
                       "gap_minutes": int(SESSION_GAP.total_seconds() // 60)} if thread else None
    call["thread"] = thread
    ix = catgen_chars.load()
    kinds, cat_call = {}, {}
    for t in thread:
        if t.get("speaker"):
            kinds.setdefault(t["speaker"], t["kind"])
            if t["kind"] in catgen_chars.CAT_KINDS:
                cat_call.setdefault(t["speaker"], t["id"])
    if thread and (ix.records or cat_call):
        names = catgen_chars.user_names(db) if ix.records else {}
        breed = catgen_chars.breeds_of(db, list(cat_call.values()))
        call["looks"] = {n: catgen_chars.resolve(ix, call["user_id"], n, k, thread[0]["at"], names, breed.get(cat_call.get(n), ""))
                         for n, k in kinds.items()}
    return call


def _clean_tags(tags):
    if not isinstance(tags, list):
        raise ValueError("tags 应是列表")
    return [t for t in dict.fromkeys(str(t).strip()[:20] for t in tags) if t][:12]


def save_label(db, ident, by, verdict=None, tags=None, note=None, line=None, starred=None):
    """保存整场评价（含 starred 黄金集星标）或单句批注，并返回最新详情。"""
    if db.execute("SELECT 1 FROM calls WHERE id = ?", (ident,)).fetchone() is None:
        raise KeyError(ident)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    tags = _clean_tags(tags or [])
    note = str(note or "")[:2000]
    if line is not None:
        line = int(line)
        if not tags and not note:
            db.execute("DELETE FROM line_labels WHERE call_id = ? AND line = ?", (ident, line))
        else:
            db.execute("INSERT OR REPLACE INTO line_labels VALUES (?,?,?,?,?,?)",
                       (ident, line, json.dumps(tags, ensure_ascii=False), note, by, at))
    else:
        if verdict not in ("", "good", "bad"):
            raise ValueError("verdict 只能是 good / bad / 空")
        prev = db.execute("SELECT COALESCE(starred, 0) FROM labels WHERE call_id = ?", (ident,)).fetchone()
        star_val = int(bool(starred)) if starred is not None else (prev[0] if prev else 0)
        db.execute("INSERT OR REPLACE INTO labels (call_id, verdict, tags, note, by, at, starred) VALUES (?,?,?,?,?,?,?)",
                   (ident, verdict, json.dumps(tags, ensure_ascii=False), note, by, at, star_val))
    db.execute("INSERT INTO label_history VALUES (?,?,?,?)", (ident, at, by, json.dumps(
        {"line": line, "verdict": verdict, "tags": tags, "note": note, "starred": starred}, ensure_ascii=False)))
    db.commit()
    return get_call(db, ident)


def stats(db, days=7, area=None):
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    scope, scope_args = ("c.at >= ?" + (" AND c.area = ?" if area else "")), [since] + ([area] if area else [])
    plain = scope.replace("c.", "")
    rows = db.execute(
        "SELECT c.area, c.kind, c.version, c.model, MIN(c.at) first, MAX(c.at) last, COUNT(*) n,"
        " SUM(l.verdict IN ('good','bad')) labeled, SUM(l.verdict = 'good') good, SUM(l.verdict = 'bad') bad,"
        " SUM(c.error != '') failed, SUM(c.flags != '[]') flagged, AVG(c.cost_cny) cost, AVG(c.duration_ms) ms"
        f" FROM calls c LEFT JOIN labels l ON l.call_id = c.id WHERE {scope}"
        " GROUP BY c.area, c.kind, c.version, c.model ORDER BY c.area, c.kind, last DESC", scope_args).fetchall()
    out = []
    for r in rows:
        group = (since, r["kind"], r["version"], r["model"])
        durations = [x[0] for x in db.execute(
            "SELECT duration_ms FROM calls WHERE at >= ? AND kind = ? AND version = ? AND model = ? AND duration_ms IS NOT NULL"
            " ORDER BY duration_ms", group)]
        tags, flags = {}, {}
        for (raw,) in db.execute("SELECT l.tags FROM labels l JOIN calls c ON c.id = l.call_id WHERE c.at >= ? AND c.kind = ?"
                                 " AND c.version = ? AND c.model = ?", group):
            for t in json.loads(raw):
                tags[t] = tags.get(t, 0) + 1
        for (raw,) in db.execute("SELECT flags FROM calls WHERE at >= ? AND kind = ? AND version = ? AND model = ?"
                                 " AND flags != '[]'", group):
            for f in json.loads(raw):
                flags[f] = flags.get(f, 0) + 1
        out.append({**dict(r), "kind_name": KINDS.get(r["kind"], r["kind"]),
                    "p95_ms": durations[max(0, math.ceil(len(durations) * 0.95) - 1)] if durations else None,
                    "tags": sorted(tags.items(), key=lambda x: -x[1])[:4],
                    "flags": [[ai_kinds.FLAG_NAMES.get(f, f), n] for f, n in sorted(flags.items(), key=lambda x: -x[1])]})
    totals = db.execute("SELECT COUNT(*) n, COALESCE(SUM(cost_cny),0) cost, SUM(error != '') failed, AVG(duration_ms) ms,"
                        f" SUM(flags != '[]') flagged FROM calls WHERE {plain}", scope_args).fetchone()
    labeled = db.execute("SELECT SUM(l.verdict='good') good, SUM(l.verdict='bad') bad FROM labels l JOIN calls c ON c.id = l.call_id"
                         f" WHERE {scope}", scope_args).fetchone()
    tag_counts, reasons, flag_counts = {}, {}, {}
    for (raw,) in db.execute(f"SELECT l.tags FROM labels l JOIN calls c ON c.id = l.call_id WHERE {scope}", scope_args):
        for t in json.loads(raw):
            tag_counts[t] = tag_counts.get(t, 0) + 1
    for (raw,) in db.execute(f"SELECT flags FROM calls WHERE {plain} AND flags != '[]'", scope_args):
        for f in json.loads(raw):
            flag_counts[ai_kinds.FLAG_NAMES.get(f, f)] = flag_counts.get(ai_kinds.FLAG_NAMES.get(f, f), 0) + 1
    for reason, n in db.execute(f"SELECT error, COUNT(*) FROM calls WHERE {plain} AND error != '' GROUP BY error"
                                " ORDER BY 2 DESC LIMIT 8", scope_args):
        reasons[reason[:60]] = n
    # the theater's topics: how often each came up and how its plays were judged
    keywords = [dict(r) for r in db.execute(
        "SELECT c.keyword, COUNT(*) n, SUM(l.verdict = 'good') good, SUM(l.verdict = 'bad') bad, SUM(c.error != '') failed"
        f" FROM calls c LEFT JOIN labels l ON l.call_id = c.id WHERE {scope} AND c.area = 'theater' AND c.keyword != ''"
        " GROUP BY c.keyword ORDER BY n DESC, MAX(c.at) DESC LIMIT 30", scope_args)]
    players = [dict(r) for r in db.execute(
        "SELECT player_text, COUNT(*) n FROM calls"
        f" WHERE {plain} AND area = 'chat' AND kind != 'cat_act' AND player_text != ''"
        " GROUP BY player_text ORDER BY n DESC LIMIT 20", scope_args)]
    return {"days": days, "area": area or "", "versions": out, "totals": {**dict(totals), **dict(labeled)},
            "tags": sorted(tag_counts.items(), key=lambda x: -x[1]), "errors": sorted(reasons.items(), key=lambda x: -x[1]),
            "flags": sorted(flag_counts.items(), key=lambda x: -x[1]), "keywords": keywords, "player_texts": players,
            "chatters": chatter_stats(db, since) if area in (None, "", "chat") else None}


def _median(values):
    v = sorted(values)
    if not v:
        return None
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


def chatter_stats(db, since, top=10):
    """How much each player chats since `since`: calls, sessions (see `_sessions_of`) and calls per session; totals,
    mean and median over players, and the top players by each. Release builds only: dev scripts would top every list."""
    rows = db.execute(f"SELECT {_SESSION_COLS} FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
                      " LEFT JOIN user_names un ON un.user_id = c.user_id"
                      " WHERE c.area = 'chat' AND c.at >= ? AND c.dev = 0", (since,)).fetchall()
    per_user = {}
    for r in rows:
        per_user.setdefault(r["user_id"], []).append(r)
    players, sources, openers, segments = [], {g: dict.fromkeys(k, 0) for g, k in SOURCE_GROUPS.items()}, {}, []
    for uid, calls in per_user.items():
        sessions = _sessions_of(calls)
        marks = chat_marks(calls)
        for r in calls:
            m = marks.get(r["id"], {})
            if m.get("opener"):
                openers[m["opener"]] = openers.get(m["opener"], 0) + 1
            if m.get("source") and not m.get("echo"):
                group = "resident" if r["kind"] == "resident" else "cat"
                sources[group][m["source"]] += 1
        for seg in sessions:
            for group in SOURCE_GROUPS:
                mine = [r for r in seg if marks.get(r["id"], {}).get("source") and not marks[r["id"]].get("echo")
                        and ("resident" if r["kind"] == "resident" else "cat") == group]
                if mine:
                    minutes = (datetime.fromisoformat(mine[-1]["at"]) - datetime.fromisoformat(mine[0]["at"])).total_seconds() / 60
                    segments.append({"group": group, "said": [marks[r["id"]]["source"] for r in mine], "minutes": minutes})
        name = next((r["player_name"] for r in sorted(calls, key=lambda r: r["at"], reverse=True) if r["player_name"]), "")
        players.append({"user_id": uid, "player_name": name, "calls": len(calls), "sessions": len(sessions),
                        "per_session": round(len(calls) / len(sessions), 2), "last": max(r["at"] for r in calls)})
    summary = {}
    for key in ("calls", "sessions", "per_session"):
        values = [p[key] for p in players]
        mean = sum(values) / len(values) if values else None
        summary[key] = {"mean": round(mean, 2) if mean is not None else None, "median": _median(values),
                        "max": max(values) if values else None}
    total_calls = sum(p["calls"] for p in players)
    total_sessions = sum(p["sessions"] for p in players)
    summary["calls"]["total"], summary["sessions"]["total"] = total_calls, total_sessions
    summary["per_session"]["total"] = round(total_calls / total_sessions, 2) if total_sessions else None
    rank = lambda key: sorted(players, key=lambda p: (p[key], p["calls"], p["last"]), reverse=True)[:top]
    return {"players": len(players), "summary": summary, "gap_minutes": int(SESSION_GAP.total_seconds() // 60),
            "top": {key: rank(key) for key in ("calls", "sessions", "per_session")},
            "sources": [{"group": g, "items": [{"id": k, "name": SOURCES[k], "n": n} for k, n in items.items()]}
                        for g, items in sources.items()],
            "openers": {"taken": openers.get("taken", 0), "missed": openers.get("missed", 0)},
            "lengths": [{"group": g, **session_lengths([x for x in segments if x["group"] == g])} for g in SOURCE_GROUPS]}


SESSION_MODES = {"typed": "只打字", "buttons": "只点按钮", "mixed": "打字和按钮都有"}


def _length_row(segs):
    turns = [len(s["said"]) for s in segs]
    return {"sessions": len(segs), "turns_mean": round(sum(turns) / len(turns), 2) if turns else None,
            "turns_median": _median(turns), "long_share": round(sum(t >= 5 for t in turns) / len(turns), 3) if turns else None,
            "minutes_median": round(_median([s["minutes"] for s in segs]), 1) if segs else None}


def session_lengths(segments):
    """How long one kind of chat (residents or cats) runs within a session, by how the player answered: by the whole
    stretch (only typed, only buttons, both) and by the first message's source. Turns are the player's messages to that
    kind in the session; minutes run from the first to the last. Correlations only: a longer stretch has more chances to
    mix, and players who type differ from players who tap."""
    by_mode, by_first = {}, {}
    for seg in segments:
        typed = sum(1 for x in seg["said"] if x == "typed")
        mode = "typed" if typed == len(seg["said"]) else "buttons" if not typed else "mixed"
        by_mode.setdefault(mode, []).append(seg)
        by_first.setdefault(seg["said"][0], []).append(seg)
    return {"by_mode": [{"id": k, "name": n, **_length_row(by_mode[k])} for k, n in SESSION_MODES.items() if k in by_mode],
            "by_first": [{"id": k, "name": n, **_length_row(by_first[k])} for k, n in SOURCES.items() if k in by_first]}
