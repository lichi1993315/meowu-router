"""AI-call ledger: one light row per AI call (no prompt text), priced in CNY, for the cost overview on /theater.

Three sources fill it:
- the router's raw logs (`OUTPUT_DIR/<user>/<time>-<id>.jsonl`): every Gemini call, failures included, read by the
  theater-ingest loop within a minute (the logs leave the server within hours, once the NAS has backed them up);
- `conversations.db` (written by metrics_exporter from the same logs): a one-off backfill of the days whose raw logs
  are already gone; it has no model column, so those rows assume the model the game ran then (`assumed_model=1`);
- catgen on the NAS (player characters / cat skins): `deploy/nas/catgen_cost_sync.py` copies each finished order's
  own cost estimate to `CATGEN_COSTS` over SSH.

Days are Beijing dates (the team's report timezone). Prices live in `PRICES` with the date they took effect, so a
price change never rewrites history; a model with no price is recorded with `cost_cny=NULL` and shown as unpriced.
"""
import hashlib
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ai_kinds
import theater_store

UTC = timezone.utc
BJ = timezone(timedelta(hours=8))
USD_TO_CNY = float(os.getenv("LLM_USD_TO_CNY", "7.25"))
# (model, effective from (UTC date), USD per million tokens: uncached input, cached input, output)
# Source: Unity LlmTokenPricing / ai.google.dev pricing, checked 2026-09-15.
PRICES = [
    ("gemini-3.5-flash-lite", "2026-01-01", 0.30, 0.03, 2.50),
    ("gemini-3.1-flash-lite", "2026-01-01", 0.25, 0.025, 1.50),
]
# the model the game sent everything to while the backfilled days ran (no model column in conversations.db)
BACKFILL_MODEL = os.getenv("LLM_BACKFILL_MODEL", "gemini-3.5-flash-lite")
# Raise when classification changes: the next ingest re-reads the raw logs still on disk.
CLASSIFIER = 1

GROUPS = {"chat": "玩家对话", "theater": "小剧场", "auto": "猫自己行动", "memory": "后台记忆", "diary": "岛屿日记",
          "gen": "角色生成", "other": "其他"}
KINDS = {
    "cat_reply": ("猫 · 快速回复", "chat"), "cat_act": ("猫 · 接着的动作", "chat"), "resident": ("居民聊天", "chat"),
    "station": ("驿站领养", "chat"),
    "live": ("双猫小剧场", "theater"), "recap": ("今日汇报", "theater"), "guess": ("猜猜是哪个词", "theater"),
    "writer": ("编剧", "theater"), "polish": ("台词润色", "theater"), "director": ("演出导演", "theater"),
    "impression": ("演后印象", "theater"),
    "cat_auto": ("猫 · 自己行动", "auto"),
    "episode": ("情节记忆", "memory"), "reflection": ("认知反思", "memory"), "memory_migration": ("旧存档记忆迁移", "memory"),
    "diary": ("岛屿日记", "diary"),
    "catgen_player": ("人物生成", "gen"), "catgen_cat": ("猫皮生成", "gen"),
    "other": ("其他", "other"),
}
# forced tool / first tool call name -> kind, for calls the prompt-key rules do not name
TOOL_KIND = {
    "save_daily_episode": "episode", "update_cognitive_fields": "reflection", "save_period_summaries": "memory_migration",
    "migrate_legacy_memories": "memory_migration", "submit_lumina_live_skit": "live", "submit_lumina_recap": "recap",
    "submit_relationship_impressions": "impression", "resident_chat": "resident", "station_chat": "station",
}
# a cat's decision tools: `cat_act` when the player just spoke to it, `cat_auto` when it acts alone
CAT_ACT_TOOLS = {"perform", "speak", "approach", "sleep", "relax", "ignore_events", "move_to", "eat", "play", "follow",
                 "interact_environment", "social"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, provider TEXT NOT NULL,
    model TEXT NOT NULL, assumed_model INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL, tool TEXT NOT NULL,
    version TEXT NOT NULL, user_id TEXT NOT NULL, platform TEXT NOT NULL, client TEXT NOT NULL, dev INTEGER NOT NULL,
    status TEXT NOT NULL, error TEXT NOT NULL, input_tokens INTEGER NOT NULL, cached_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, credits REAL NOT NULL DEFAULT 0, cost_cny REAL, duration_ms REAL, ref TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ledger_day ON ledger(day, dev);
CREATE INDEX IF NOT EXISTS ledger_user ON ledger(user_id, day);
CREATE TABLE IF NOT EXISTS seen (path TEXT PRIMARY KEY, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts (key TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_names (
    user_id TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def remember_user_name(db, user_id, name, at):
    """记录 user_id 对应的最新真实玩家昵称，供成本排行榜与异常告警展示。"""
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
COLUMNS = ("id", "at", "day", "source", "provider", "model", "assumed_model", "kind", "tool", "version", "user_id",
           "platform", "client", "dev", "status", "error", "input_tokens", "cached_tokens", "output_tokens", "credits",
           "cost_cny", "duration_ms", "ref")


def connect(path=None):
    db = sqlite3.connect(path or os.getenv("LEDGER_DB", "/app/data/llm_ledger.sqlite3"), timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    db.commit()
    return db


def _meta(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def _set_meta(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, str(value)))


# ---------- prices ----------

def price_of(model, at_iso):
    """(input, cached, output) USD per million tokens in force at `at_iso`, or None when the model has no price."""
    day = (at_iso or "")[:10]
    best = None
    for name, since, inp, cached, out in PRICES:
        if name == model and since <= day and (best is None or since > best[0]):
            best = (since, (inp, cached, out))
    return best[1] if best else None


def cost_cny(model, at_iso, input_tokens, cached, output_tokens):
    rate = price_of(model, at_iso)
    if rate is None:
        return None
    usd = (max(0, input_tokens - cached) * rate[0] + cached * rate[1] + output_tokens * rate[2]) / 1e6
    return round(usd * USD_TO_CNY, 6)


def bj_day(at_iso):
    try:
        return datetime.fromisoformat(at_iso).astimezone(BJ).date().isoformat()
    except (TypeError, ValueError):
        return datetime.now(BJ).date().isoformat()


def bj_today(now=None):
    return datetime.fromtimestamp(now or time.time(), BJ).date().isoformat()


# ---------- classification ----------

def _tool_of(body, response):
    choice = (body or {}).get("tool_choice")
    if isinstance(choice, dict):
        name = (choice.get("function") or {}).get("name")
        if name:
            return str(name)
    calls = ai_kinds.tool_calls(response if isinstance(response, dict) else None)
    return calls[0][0] if calls else ""


def kind_of(body, response, path=""):
    """(kind, tool, version) of one logged call; never None: anything unnamed is `other`."""
    tool = _tool_of(body, response)
    theater = theater_store.classify(body)
    if theater:
        return theater[0], tool, theater[1]
    named = ai_kinds.classify(body, path, sample=False)
    if named and named[1] != "other":
        return named[1], tool, named[2]
    if tool.startswith("submit_island_diary"):
        return "diary", tool, ""
    if tool in TOOL_KIND:
        return TOOL_KIND[tool], tool, ""
    if tool in CAT_ACT_TOOLS:
        return ("cat_act" if ai_kinds.player_said("cat_act", body)[1] else "cat_auto"), tool, ""
    return "other", tool, (named[2] if named else "")


def kind_of_action(action, has_player_words):
    """Kind of a conversations.db row (only the tool name and whether the player said something are known)."""
    action = action or ""
    if not action:
        return "cat_reply"  # no tools: the one-line reply (to words, or to a pat, a gift…)
    if action.startswith("submit_island_diary"):
        return "diary"
    if action in TOOL_KIND:
        return TOOL_KIND[action]
    if action in CAT_ACT_TOOLS:
        return "cat_act" if has_player_words else "cat_auto"
    return "other"


# ---------- ingest: raw router logs ----------

def row_from_log(rel, request, response):
    body = request.get("body") if isinstance(request.get("body"), dict) else {}
    resp_body = (response or {}).get("body")
    resp = resp_body if isinstance(resp_body, dict) else None
    kind, tool, version = kind_of(body, resp, rel)
    headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
    status = (response or {}).get("status_code")
    model = (resp or {}).get("model") or body.get("model") or ""
    inp, cached, out = theater_store.usage_of(resp)
    inp, cached, out = inp or 0, cached or 0, out or 0
    if response is None:
        state, error = "error", "没有收到响应"
    elif status and status != 200:
        detail = (resp or {}).get("error") if resp else resp_body
        state, error = "error", f"HTTP {status} {json.dumps(detail, ensure_ascii=False)[:200] if detail else ''}".strip()
    else:
        state, error = "ok", ""
    user = str(request.get("user_id") or "anonymous_user")
    agent = headers.get("user-agent", "")
    client = headers.get("x-client-version") or ("node" if agent.startswith("node") else agent[:40])
    dev = headers.get("x-is-development-build") == "true" or user == "anonymous_user" or "dev" in client
    at = theater_store._utc_iso(request.get("timestamp"))
    return {
        "id": theater_store.call_id(rel), "at": at, "day": bj_day(at), "source": "router", "provider": "gemini",
        "model": model, "assumed_model": 0, "kind": kind, "tool": tool, "version": version or "", "user_id": user,
        "platform": headers.get("x-client-platform", ""), "client": client, "dev": int(dev), "status": state,
        "error": error, "input_tokens": inp, "cached_tokens": cached, "output_tokens": out, "credits": 0,
        "cost_cny": cost_cny(model, at, inp, cached, out), "duration_ms": (response or {}).get("duration_ms"),
        "ref": rel,
    }


def _put(db, row, replace=True):
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    cur = db.execute(f"{verb} INTO ledger ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                     [row[c] for c in COLUMNS])
    return cur.rowcount


def ingest_logs(db, output_dir=None, now=None):
    """Ledger rows for the raw logs not read yet; returns how many were written."""
    root = Path(output_dir or os.getenv("OUTPUT_DIR", "/app/output"))
    now = now or time.time()
    if _meta(db, "classifier") != str(CLASSIFIER):
        db.execute("DELETE FROM seen")
        _set_meta(db, "classifier", CLASSIFIER)
    seen = {r["path"]: r["size"] for r in db.execute("SELECT path, size FROM seen")}
    written = 0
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
                records = theater_store._read(entry.path)
            except OSError:
                continue
            request = records.get("request")
            if request is None:
                continue
            if records.get("response") is None and now - st.st_mtime < theater_store.PENDING_SECONDS:
                continue  # still waiting for the answer
            row = row_from_log(rel, request, records.get("response"))
            written += _put(db, row)
            # 顺手从原始请求体提取玩家真实昵称，写入成本库映射表
            body = request.get("body") or {}
            if isinstance(body, dict):
                remember_user_name(db, row["user_id"], ai_kinds.player_name_of(row["kind"], body), row["at"])
            db.execute("INSERT OR REPLACE INTO seen VALUES (?, ?)", (rel, st.st_size))
    db.commit()
    return written


# ---------- ingest: conversations.db backfill ----------

def backfill_conversations(db, conversations_path=None, days=30, now=None):
    """Rows for the past `days` from conversations.db that the raw logs no longer cover (INSERT OR IGNORE)."""
    path = conversations_path or os.getenv("CONVERSATIONS_DB", "/app/data/conversations.db")
    if not os.path.exists(path):
        return 0
    since = datetime.fromtimestamp((now or time.time()) - days * 86400, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    written = 0
    try:
        rows = src.execute(
            "SELECT id, timestamp, user_id, ai_action, length(user_query) > 0, duration_ms, prompt_tokens,"
            " completion_tokens, cached_tokens, file_path, client_version, client_platform, is_development_build"
            " FROM conversations WHERE timestamp >= ? AND message_type = 'chat'", (since,))
        for (cid, stamp, user, action, said, ms, inp, out, cached, file_path, client, platform, dev) in rows:
            rel = "/".join(str(file_path or "").split("/")[-2:]).split("#")[0]
            at = theater_store._utc_iso(stamp)
            inp, out, cached = inp or 0, out or 0, cached or 0
            row = {
                "id": theater_store.call_id(rel) if rel else "conv:" + str(cid), "at": at, "day": bj_day(at),
                "source": "router", "provider": "gemini", "model": BACKFILL_MODEL, "assumed_model": 1,
                "kind": kind_of_action(action, bool(said)), "tool": action or "", "version": "", "user_id": user or "",
                "platform": platform or "", "client": client or "", "dev": int(bool(dev)), "status": "ok", "error": "",
                "input_tokens": inp, "cached_tokens": cached, "output_tokens": out, "credits": 0,
                "cost_cny": cost_cny(BACKFILL_MODEL, at, inp, cached, out), "duration_ms": ms,
                "ref": "conversations:" + str(cid),
            }
            written += _put(db, row, replace=False)
    finally:
        src.close()
    db.commit()
    return written


# ---------- ingest: catgen orders (NAS) ----------

def row_from_catgen(order):
    """One catgen order (as written by deploy/nas/catgen_cost_sync.py) -> ledger row."""
    at = datetime.fromtimestamp((order.get("ended") or order.get("created") or 0) / 1000, UTC).isoformat(timespec="seconds")
    tokens = order.get("tokens") or {}
    total = order.get("total_cny")
    return {
        "id": "catgen:" + str(order["id"]), "at": at, "day": bj_day(at), "source": "catgen", "provider": "codex",
        "model": str(order.get("model") or ""), "assumed_model": 0,
        "kind": "catgen_player" if order.get("type") == "player" else "catgen_cat", "tool": str(order.get("code") or ""),
        "version": str(order.get("skill") or "")[:12], "user_id": str(order.get("player_id") or ""),
        "platform": str(order.get("client") or ""), "client": str(order.get("client_version") or ""),
        "dev": int(bool(order.get("dev"))), "status": "ok" if order.get("state") == "done" else "error",
        "error": "" if order.get("state") == "done" else str(order.get("state") or ""),
        "input_tokens": int(tokens.get("input") or 0), "cached_tokens": int(tokens.get("cached") or 0),
        "output_tokens": int(tokens.get("output") or 0), "credits": float(order.get("credits") or 0),
        "cost_cny": None if total is None else round(float(total), 4), "duration_ms": order.get("duration_ms"),
        "ref": "catgen:" + str(order["id"]),
    }


def ingest_catgen(db, path=None):
    """Re-read the synced catgen file when it changed; returns how many orders were written."""
    file = Path(path or os.getenv("CATGEN_COSTS", "/app/data/catgen_costs.jsonl"))
    if not file.is_file():
        return 0
    stamp = f"{file.stat().st_mtime_ns}:{file.stat().st_size}"
    if _meta(db, "catgen_file") == stamp:
        return 0
    written = 0
    for line in file.read_text(encoding="utf-8").splitlines():
        try:
            order = json.loads(line)
        except ValueError:
            continue
        if isinstance(order, dict) and order.get("id"):
            written += _put(db, row_from_catgen(order))
    _set_meta(db, "catgen_file", stamp)
    db.commit()
    return written


# ---------- reading ----------

def _dev_cond(dev):
    return "" if dev == "all" else " AND dev = 1" if dev == "1" else " AND dev = 0"


def _kind_meta(kind):
    name, group = KINDS.get(kind, (kind, "other"))
    return {"kind": kind, "name": name, "group": group, "group_name": GROUPS[group]}


def _pctl(values, q):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return values[min(len(values) - 1, int(q * len(values)))]


def _day_list(end, days):
    d = datetime.fromisoformat(end).date()
    return [(d - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]


def summary(db, days=30, dev="0", now=None):
    """Daily totals per group for the bar chart, and the headline numbers."""
    today = bj_today(now)
    span = _day_list(today, days)
    cond = _dev_cond(dev)
    daily = {d: {"day": d, "cost": 0.0, "n": 0, "users": 0, "groups": {}} for d in span}
    for r in db.execute(f"SELECT day, kind, COUNT(*) n, SUM(COALESCE(cost_cny, 0)) cost FROM ledger"
                        f" WHERE day >= ? {cond} GROUP BY day, kind", (span[0],)):
        if r["day"] not in daily:
            continue
        g = _kind_meta(r["kind"])["group"]
        slot = daily[r["day"]]
        slot["cost"] += r["cost"]
        slot["n"] += r["n"]
        slot["groups"][g] = slot["groups"].get(g, 0.0) + r["cost"]
    for r in db.execute(f"SELECT day, COUNT(DISTINCT user_id) u FROM ledger WHERE day >= ? {cond} GROUP BY day", (span[0],)):
        if r["day"] in daily:
            daily[r["day"]]["users"] = r["u"]

    def totals(day):
        r = db.execute(f"SELECT COUNT(*) n, COUNT(DISTINCT user_id) users, SUM(COALESCE(cost_cny,0)) cost,"
                       f" SUM(status != 'ok') errors, SUM(input_tokens) inp, SUM(cached_tokens) cached,"
                       f" SUM(provider = 'jev') jev, SUM(provider = 'gemini') gemini"
                       f" FROM ledger WHERE day = ? {cond}", (day,)).fetchone()
        return {k: (r[k] or 0) for k in r.keys()}

    t, y = totals(today), totals((datetime.fromisoformat(today) - timedelta(days=1)).date().isoformat())
    w = totals((datetime.fromisoformat(today) - timedelta(days=7)).date().isoformat())
    lw = totals((datetime.fromisoformat(today) - timedelta(days=8)).date().isoformat())
    past7 = [daily[d]["cost"] for d in span[-8:-1]] if len(span) >= 8 else [daily[d]["cost"] for d in span[:-1]]
    elapsed = (datetime.fromtimestamp(now or time.time(), BJ) - datetime.fromisoformat(today).replace(tzinfo=BJ)).total_seconds()
    unpriced = [dict(r) for r in db.execute(
        f"SELECT model, provider, COUNT(*) n FROM ledger WHERE day >= ? AND cost_cny IS NULL {cond} GROUP BY model, provider",
        (span[0],))]
    assumed = db.execute(f"SELECT MIN(day), MAX(day) FROM ledger WHERE assumed_model = 1 AND day >= ? {cond}",
                         (span[0],)).fetchone()
    return {
        "today": today, "days": days, "groups": GROUPS, "daily": list(daily.values()),
        "kpi": {
            "today": t, "yesterday": y, "week_ago": w, "yesterday_week_ago": lw,
            "projected_today": t["cost"] * 86400 / max(elapsed, 600),
            "avg7": sum(past7) / len(past7) if past7 else 0,
        },
        "unpriced": unpriced, "assumed": {"from": assumed[0], "to": assumed[1]} if assumed[0] else None,
        "annotations": ANNOTATIONS, "budget": BUDGET_CNY,
    }


# dates the chart marks (Beijing dates)
ANNOTATIONS = [{"day": "2026-12-01", "text": "关闭岛屿日记自动生成（新版本起生效）"}]
BUDGET_CNY = float(os.getenv("LLM_DAILY_BUDGET_CNY", "0") or 0)


def kinds(db, start, end, dev="0"):
    """Per-kind totals for [start, end] (Beijing dates) and the same-length period before it."""
    cond = _dev_cond(dev)
    length = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days + 1
    prev_end = (datetime.fromisoformat(start) - timedelta(days=1)).date().isoformat()
    prev_start = (datetime.fromisoformat(start) - timedelta(days=length)).date().isoformat()
    prev = {r["kind"]: r["cost"] for r in db.execute(
        f"SELECT kind, SUM(COALESCE(cost_cny,0)) cost FROM ledger WHERE day BETWEEN ? AND ? {cond} GROUP BY kind",
        (prev_start, prev_end))}
    durations = {}
    for r in db.execute(f"SELECT kind, duration_ms FROM ledger WHERE day BETWEEN ? AND ? {cond}", (start, end)):
        durations.setdefault(r["kind"], []).append(r["duration_ms"])
    out = []
    for r in db.execute(
            f"SELECT kind, COUNT(*) n, COUNT(DISTINCT user_id) users, SUM(input_tokens) inp, SUM(cached_tokens) cached,"
            f" SUM(output_tokens) out, SUM(credits) credits, SUM(COALESCE(cost_cny,0)) cost, SUM(cost_cny IS NULL) unpriced,"
            f" SUM(status != 'ok') errors, MAX(input_tokens) max_inp, GROUP_CONCAT(DISTINCT model) models"
            f" FROM ledger WHERE day BETWEEN ? AND ? {cond} GROUP BY kind", (start, end)):
        d = dict(r)
        d.update(_kind_meta(r["kind"]))
        d["p50_ms"], d["p90_ms"] = _pctl(durations.get(r["kind"], []), .5), _pctl(durations.get(r["kind"], []), .9)
        d["prev_cost"] = prev.get(r["kind"])
        out.append(d)
    out.sort(key=lambda x: -x["cost"])
    total = sum(x["cost"] for x in out)
    for x in out:
        x["share"] = x["cost"] / total if total else 0
    versions = [dict(r) for r in db.execute(
        f"SELECT kind, version, model, COUNT(*) n, SUM(COALESCE(cost_cny,0)) cost, SUM(input_tokens) inp,"
        f" MIN(at) first, MAX(at) last FROM ledger WHERE day BETWEEN ? AND ? {cond}"
        f" GROUP BY kind, version, model ORDER BY kind, cost DESC", (start, end))]
    return {"start": start, "end": end, "prev": [prev_start, prev_end], "total": total, "kinds": out,
            "versions": versions}


def players(db, day, dev="0", limit=20):
    """The players who cost the most on `day`, with cost per hour of calls (a busy loop shows up as a high rate)."""
    cond = _dev_cond(dev)
    out = []
    for r in db.execute(
            f"SELECT l.user_id, COALESCE(un.name, '') player_name, COUNT(*) n, SUM(COALESCE(l.cost_cny,0)) cost,"
            f" MIN(l.at) first, MAX(l.at) last,"
            f" SUM(CASE WHEN l.source = 'router' THEN COALESCE(l.cost_cny,0) ELSE 0 END) api_cost,"
            f" MIN(CASE WHEN l.source = 'router' THEN l.at END) api_first, MAX(CASE WHEN l.source = 'router' THEN l.at END) api_last,"
            f" GROUP_CONCAT(DISTINCT l.client) clients FROM ledger l"
            f" LEFT JOIN user_names un ON un.user_id = l.user_id WHERE l.day = ? {cond.replace('dev =', 'l.dev =')}"
            f" GROUP BY l.user_id ORDER BY cost DESC LIMIT ?", (day, limit)):
        d = dict(r)
        # per hour of API calls only: a busy loop shows up here; a catgen order is one priced purchase, not a rate
        span = (datetime.fromisoformat(r["api_last"]) - datetime.fromisoformat(r["api_first"])).total_seconds() \
            if r["api_first"] else 0
        d["hours"] = max(span, 600) / 3600
        d["per_hour"] = r["api_cost"] / d["hours"] if r["api_first"] else 0
        top = db.execute(f"SELECT kind, SUM(COALESCE(cost_cny,0)) c, COUNT(*) n FROM ledger WHERE day = ? AND user_id = ? {cond}"
                         f" GROUP BY kind ORDER BY c DESC LIMIT 3", (day, r["user_id"])).fetchall()
        d["top"] = [{**_kind_meta(x["kind"]), "cost": x["c"], "n": x["n"]} for x in top]
        out.append(d)
    return {"day": day, "players": out}


def timeline(db, user_id, day, limit=1000):
    rows = [dict(r) for r in db.execute(
        "SELECT id, at, source, provider, model, kind, tool, version, status, error, input_tokens, cached_tokens,"
        " output_tokens, credits, cost_cny, duration_ms, ref FROM ledger WHERE user_id = ? AND day = ? ORDER BY at LIMIT ?",
        (user_id, day, limit))]
    for r in rows:
        r.update(_kind_meta(r["kind"]))
    ur = db.execute("SELECT name FROM user_names WHERE user_id = ?", (user_id,)).fetchone()
    return {"user_id": user_id, "player_name": ur["name"] if ur else "", "day": day, "calls": rows}


# ---------- anomalies ----------

LOOP_PER_HOUR = int(os.getenv("LLM_ALERT_LOOP_PER_HOUR", "60"))
BIG_INPUT = int(os.getenv("LLM_ALERT_BIG_INPUT", "50000"))
SPIKE_RATIO = float(os.getenv("LLM_ALERT_SPIKE_RATIO", "2"))
SPIKE_MIN_CNY = float(os.getenv("LLM_ALERT_SPIKE_MIN_CNY", "5"))
ERROR_RATE = float(os.getenv("LLM_ALERT_ERROR_RATE", "0.2"))


def anomalies(db, day, dev="0", now=None):
    """Things worth a look on `day`; each has a stable `key` so an alert goes out once."""
    cond = _dev_cond(dev)
    out = []
    for r in db.execute(
            f"SELECT l.user_id, COALESCE(un.name, '') player_name, l.kind, substr(l.at, 1, 13) hour, COUNT(*) n,"
            f" SUM(COALESCE(l.cost_cny,0)) cost FROM ledger l LEFT JOIN user_names un ON un.user_id = l.user_id"
            f" WHERE l.day = ? {cond.replace('dev =', 'l.dev =')} GROUP BY l.user_id, l.kind, hour HAVING n > ? ORDER BY n DESC",
            (day, LOOP_PER_HOUR)):
        km = _kind_meta(r["kind"])
        out.append({"rule": "loop", "level": "bad", "key": f"loop|{r['user_id']}|{r['kind']}|{r['hour']}",
                    "kind": r["kind"], "user_id": r["user_id"], "player_name": r["player_name"],
                    "text": f"同一玩家 1 小时内调用「{km['name']}」{r['n']} 次（¥{r['cost']:.2f}），可能在循环空转"})
    past = (datetime.fromisoformat(day) - timedelta(days=7)).date().isoformat()
    prev = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat()
    avg = {r["kind"]: r["c"] / 7 for r in db.execute(
        f"SELECT kind, SUM(COALESCE(cost_cny,0)) c FROM ledger WHERE day BETWEEN ? AND ? {cond} GROUP BY kind", (past, prev))}
    for r in db.execute(f"SELECT kind, SUM(COALESCE(cost_cny,0)) c, COUNT(*) n, SUM(status != 'ok') e, MAX(input_tokens) mx,"
                        f" SUM(source = 'router' AND input_tokens > ?) big FROM ledger WHERE day = ? {cond} GROUP BY kind",
                        (BIG_INPUT, day)):
        km = _kind_meta(r["kind"])
        base = avg.get(r["kind"], 0)
        if r["c"] >= SPIKE_MIN_CNY and r["c"] > base * SPIKE_RATIO:
            out.append({"rule": "spike", "level": "warn", "key": f"spike|{r['kind']}|{day}", "kind": r["kind"],
                        "text": f"「{km['name']}」今天已花 ¥{r['c']:.2f}，是近 7 天日均 ¥{base:.2f} 的 {r['c'] / base:.1f} 倍"
                        if base else f"「{km['name']}」今天已花 ¥{r['c']:.2f}，近 7 天没有这类调用"})
        if r["big"]:
            out.append({"rule": "big_input", "level": "warn", "key": f"big|{r['kind']}|{day}", "kind": r["kind"],
                        "text": f"「{km['name']}」有 {r['big']} 次单次输入超过 {BIG_INPUT:,} token（最大 {r['mx']:,}）"})
        if r["n"] >= 20 and r["e"] / r["n"] > ERROR_RATE:
            out.append({"rule": "errors", "level": "bad", "key": f"err|{r['kind']}|{day}", "kind": r["kind"],
                        "text": f"「{km['name']}」失败率 {r['e'] / r['n']:.0%}（{r['e']}/{r['n']}）"})
    for r in db.execute(f"SELECT model, provider, COUNT(*) n FROM ledger WHERE day = ? AND cost_cny IS NULL {cond}"
                        f" GROUP BY model, provider", (day,)):
        out.append({"rule": "unpriced", "level": "warn", "key": f"unpriced|{r['provider']}|{r['model']}|{day}",
                    "text": f"{r['n']} 次调用的模型「{r['model'] or '空'}」（{r['provider']}）没有价格，成本按 0 显示"})
    other = db.execute(f"SELECT COUNT(*) FROM ledger WHERE day = ? AND kind = 'other' {cond}", (day,)).fetchone()[0]
    if other:
        out.append({"rule": "unknown_kind", "level": "info", "key": f"other|{day}",
                    "text": f"{other} 次调用认不出类别（归在「其他」），需要补分类规则"})
    if BUDGET_CNY and day == bj_today(now):
        s = summary(db, 1, dev, now)["kpi"]
        if s["projected_today"] > BUDGET_CNY:
            out.append({"rule": "budget", "level": "bad", "key": f"budget|{day}",
                        "text": f"按目前速度今天预计花 ¥{s['projected_today']:.0f}，超过每日预算 ¥{BUDGET_CNY:.0f}"})
    return out


# ---------- Feishu ----------

def _feishu_send(text):
    """Send one text message to the team alert chat; False (never raises) when not configured or it fails."""
    import urllib.request
    app_id, secret, chat = (os.getenv(k, "").strip() for k in ("FEISHU_BOT_API_KEY", "FEISHU_BOT_API_SECRET", "FEISHU_CHAT_ID"))
    if not (app_id and secret and chat) or os.getenv("LLM_COST_FEISHU", "true").lower() == "false":
        return False
    api = "https://open.feishu.cn/open-apis"

    def post(url, data, token=None):
        req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json; charset=utf-8",
                                                                      **({"Authorization": "Bearer " + token} if token else {})})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    try:
        token = post(api + "/auth/v3/tenant_access_token/internal", {"app_id": app_id, "app_secret": secret}).get("tenant_access_token")
        if not token:
            return False
        kind = os.getenv("FEISHU_RECEIVE_ID_TYPE", "chat_id").strip() or "chat_id"
        uid = hashlib.sha256(("llm-cost:" + text).encode()).hexdigest()[:32]
        return post(f"{api}/im/v1/messages?receive_id_type={kind}", {"receive_id": chat, "msg_type": "text",
                    "content": json.dumps({"text": text}, ensure_ascii=False), "uuid": uid}, token).get("code") == 0
    except Exception as exc:  # network, auth: the next round tries again
        print(f"[llm-ledger] feishu send failed: {type(exc).__name__}", flush=True)
        return False


BOARD_URL = os.getenv("THEATER_PUBLIC_URL", "https://api.meowuisland.com/theater")


def alert_new(db, now=None, send=_feishu_send):
    """Send today's anomalies that were not sent yet, as one message; returns how many were new."""
    day = bj_today(now)
    fresh = [a for a in anomalies(db, day, now=now) if a["level"] != "info"
             and not db.execute("SELECT 1 FROM alerts WHERE key = ?", (a["key"],)).fetchone()]
    if not fresh:
        return 0
    lines = [f"⚠️ AI 成本异常（{day}）"] + [f"· {a['text']}" + (f"（玩家 {a.get('player_name') + ' · ' if a.get('player_name') else ''}{a['user_id'][:8]}…）" if a.get("user_id") else "")
                                         for a in fresh[:10]]
    if len(fresh) > 10:
        lines.append(f"· 还有 {len(fresh) - 10} 条，见面板")
    lines.append(BOARD_URL + "?tab=cost")
    if send("\n".join(lines)):
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        db.executemany("INSERT OR REPLACE INTO alerts VALUES (?, ?)", [(a["key"], stamp) for a in fresh])
        db.commit()
    return len(fresh)


REPORT_HOUR = int(os.getenv("LLM_COST_REPORT_HOUR", "9"))


def daily_report_text(db, day):
    k = kinds(db, day, day)
    week_before = (datetime.fromisoformat(day) - timedelta(days=7)).date().isoformat()
    t = summary(db, 8, now=datetime.fromisoformat(day).replace(hour=23, tzinfo=BJ).timestamp())["kpi"]["today"]
    lw = db.execute("SELECT SUM(COALESCE(cost_cny,0)) FROM ledger WHERE day = ? AND dev = 0", (week_before,)).fetchone()[0] or 0
    change = f"，比上周同日 {'+' if t['cost'] >= lw else ''}{(t['cost'] - lw) / lw:.0%}" if lw else ""
    lines = [f"📊 AI 成本日报 {day}",
             f"总成本 ¥{t['cost']:.2f}{change}；调用 {t['n']:,} 次，玩家 {t['users']} 人，人均 ¥{t['cost'] / max(1, t['users']):.2f}",
             "前 5 大类别："]
    for x in k["kinds"][:5]:
        lines.append(f"· {x['name']} ¥{x['cost']:.2f}（{x['share']:.0%}，{x['n']:,} 次）")
    warn = [a for a in anomalies(db, day) if a["level"] != "info"]
    if warn:
        lines.append(f"异常 {len(warn)} 条：")
        lines += [f"· {a['text']}" for a in warn[:5]]
    lines.append(BOARD_URL + "?tab=cost")
    return "\n".join(lines)


def maybe_daily_report(db, now=None, send=_feishu_send):
    """Yesterday's report once a day, after REPORT_HOUR Beijing time; returns whether it went out."""
    when = datetime.fromtimestamp(now or time.time(), BJ)
    yesterday = (when.date() - timedelta(days=1)).isoformat()
    if when.hour < REPORT_HOUR or _meta(db, "report_day") == yesterday:
        return False
    if not db.execute("SELECT 1 FROM ledger WHERE day = ? LIMIT 1", (yesterday,)).fetchone():
        return False
    if send(daily_report_text(db, yesterday)):
        _set_meta(db, "report_day", yesterday)
        db.commit()
        return True
    return False


def run_round(db, now=None, send=_feishu_send):
    """One ingest-loop round: new logs, catgen orders, the first-run backfill, alerts, the daily report."""
    written = ingest_logs(db, now=now) + ingest_catgen(db)
    if _meta(db, "backfill") is None:
        written += backfill_conversations(db, now=now)
        _set_meta(db, "backfill", datetime.now(UTC).isoformat(timespec="seconds"))
        _set_meta(db, "report_day", (datetime.fromtimestamp(now or time.time(), BJ).date() - timedelta(days=1)).isoformat())
        # history is not news: mark what is already there as sent
        day = bj_today(now)
        db.executemany("INSERT OR IGNORE INTO alerts VALUES (?, ?)",
                       [(a["key"], "backfill") for a in anomalies(db, day, now=now)])
        db.commit()
    alert_new(db, now=now, send=send)
    maybe_daily_report(db, now=now, send=send)
    return written
