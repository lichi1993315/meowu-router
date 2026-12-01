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
CLASSIFIER = 3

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
"""


def connect(path=None):
    db = sqlite3.connect(path or os.getenv("THEATER_DB", "/app/data/theater_monitor.sqlite3"), timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    have = {r[1] for r in db.execute("PRAGMA table_info(calls)")}
    for name, decl in NEW_COLUMNS.items():
        if name not in have:
            db.execute(f"ALTER TABLE calls ADD COLUMN {name} {decl}")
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
    m = re.search(r"lumina-(live|recap|guess)[:-]([0-9a-f]{7,40})", key)
    if m:
        return m.group(1), m.group(2)[:12]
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
    flag = q.get("flag")
    if flag == "any":
        where.append("c.flags != '[]'")
    elif flag in ai_kinds.FLAG_NAMES:
        where.append("c.flags LIKE ?")
        args.append(f'%"{flag}"%')
    verdict = q.get("verdict")
    if verdict == "todo":
        where.append("COALESCE(l.verdict, '') = ''")
    elif verdict in ("good", "bad"):
        where.append("l.verdict = ?")
        args.append(verdict)
    if q.get("q"):
        like = "%" + q["q"].replace("%", "") + "%"
        cols = ("user_id", "title", "client", "snippet", "player_name", "player_text", "reply_text", "keyword", "words")
        where.append("(" + " OR ".join(f"c.{c} LIKE ?" for c in cols) + ")")
        args += [like] * len(cols)
    return (" WHERE " + " AND ".join(where)) if where else "", args


def _row(r):
    out = dict(r)
    for key in ("words", "flags"):
        if key in out:
            out[key] = json.loads(out[key] or "[]")
    return out


def list_calls(db, q, limit=200):
    where, args = _filters(q)
    cols = ", ".join("c." + c.strip() for c in LIST_COLUMNS.split(","))
    rows = db.execute(f"SELECT {cols}, COALESCE(l.verdict,'') verdict FROM calls c LEFT JOIN labels l ON l.call_id = c.id"
                      f"{where} ORDER BY c.at DESC LIMIT ?", args + [limit]).fetchall()
    total = db.execute(f"SELECT COUNT(*), COALESCE(SUM(c.cost_cny),0) FROM calls c LEFT JOIN labels l ON l.call_id = c.id{where}",
                       args).fetchone()
    return {"items": [_row(r) for r in rows], "total": total[0], "cost_cny": total[1]}


def facets(db, area=None):
    cond, args = ("WHERE area = ?", [area]) if area else ("", [])
    pick = lambda col: [r[0] for r in db.execute(
        f"SELECT {col} FROM calls {cond} GROUP BY {col} ORDER BY MAX(at) DESC LIMIT 50", args)]
    counts = dict(db.execute("SELECT area, COUNT(*) FROM calls GROUP BY area").fetchall())
    return {"areas": [{"id": a, "name": n, "count": counts.get(a, 0)} for a, n in AREAS.items()],
            "kinds": [{"id": k, "name": KINDS.get(k, k)} for k in pick("kind")], "versions": pick("version"),
            "clients": pick("client"), "tags": list(TAGS_BY_AREA.get(area or "theater", TAGS)),
            "tags_by_area": {a: list(t) for a, t in TAGS_BY_AREA.items()},
            "flags": [{"id": f, "name": n} for f, n in ai_kinds.FLAG_NAMES.items()],
            "background_percent": ai_kinds.BACKGROUND_PERCENT}


def get_call(db, ident):
    row = db.execute("SELECT * FROM calls WHERE id = ?", (ident,)).fetchone()
    if row is None:
        return None
    call = _row(row)
    call["request"], call["response"] = _unpack(call["request"]), _unpack(call["response"])
    try:
        call["output"] = json.loads(call["output"]) if call["output"] else None
        call["output_raw"] = None
    except ValueError:
        call["output_raw"], call["output"] = call["output"], None
    call["kind_name"] = KINDS.get(call["kind"], call["kind"])
    call["area_name"] = AREAS.get(call["area"], call["area"])
    call["flag_names"] = [ai_kinds.FLAG_NAMES.get(f, f) for f in call["flags"]]
    label = db.execute("SELECT verdict, tags, note, by, at FROM labels WHERE call_id = ?", (ident,)).fetchone()
    call["label"] = {**dict(label), "tags": json.loads(label["tags"])} if label else None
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
    # the conversation around it: this player's chats with the same speaker within half an hour either side
    call["thread"] = [_row(r) for r in db.execute(
        "SELECT c.id, c.at, c.kind, c.player_name, c.player_text, c.reply_text, c.flags, c.error,"
        " COALESCE(l.verdict, '') verdict FROM calls c LEFT JOIN labels l ON l.call_id = c.id WHERE c.user_id = ?"
        " AND c.area = 'chat' AND c.speaker = ? AND ABS(julianday(c.at) - julianday(?)) < 30.0/1440 ORDER BY c.at LIMIT 60",
        (call["user_id"], call["speaker"], call["at"]))] if call["area"] == "chat" else []
    return call


def _clean_tags(tags):
    if not isinstance(tags, list):
        raise ValueError("tags 应是列表")
    return [t for t in dict.fromkeys(str(t).strip()[:20] for t in tags) if t][:12]


def save_label(db, ident, by, verdict=None, tags=None, note=None, line=None):
    """Set the call's verdict / tags / note, or one line's tags / note (line given). Returns the stored label."""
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
        db.execute("INSERT OR REPLACE INTO labels VALUES (?,?,?,?,?,?)",
                   (ident, verdict, json.dumps(tags, ensure_ascii=False), note, by, at))
    db.execute("INSERT INTO label_history VALUES (?,?,?,?)", (ident, at, by, json.dumps(
        {"line": line, "verdict": verdict, "tags": tags, "note": note}, ensure_ascii=False)))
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
            "flags": sorted(flag_counts.items(), key=lambda x: -x[1]), "keywords": keywords, "player_texts": players}
