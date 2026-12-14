"""Authenticated review board for LLM calls (/theater): the little theater, player chats, background writing; a static page and its JSON API.

Signs in with the bug board's credentials (BUG_ADMIN_CREDENTIALS) under its own cookie scoped to /theater.
"""
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from html import escape
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import bug_views
import catgen_chars
import llm_ledger
import theater_prompts
import theater_store

ROOT = "/theater"
COOKIE = "router_theater_session"
MAX_AGE = 12 * 3600
STATIC = Path(__file__).resolve().parent / "theater_static"
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
          "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


def _token(secret):
    seed = f"{int(time.time()) + MAX_AGE}.{secrets.token_hex(16)}"
    return f"{seed}.{bug_views.signature(secret, seed)}"


def _valid(header, secret):
    try:
        value = SimpleCookie(header or "")[COOKIE].value
        if not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{32}\.[a-f0-9]{64}", value):
            return False
        expires, _, signed = value.split(".")
        return int(expires) > time.time() and hmac.compare_digest(
            bug_views.signature(secret, value.rsplit(".", 1)[0]), signed)
    except (CookieError, KeyError, ValueError):
        return False


def _cookie(value):
    return (f"{COOKIE}={value}; Path={ROOT}; Max-Age={MAX_AGE if value else 0}; Secure; HttpOnly; SameSite=Strict")


def _send(handler, status, body, content_type, headers=None):
    handler.send_response(status)
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    if "Cache-Control" not in (headers or {}):
        handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header("Content-Security-Policy", POLICY)
    handler.end_headers()
    handler.wfile.write(body)


def _json(handler, status, data):
    _send(handler, status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")


def _html(handler, status, html, headers=None):
    _send(handler, status, html.encode(), "text/html; charset=utf-8", headers)


def _login_page(failed=False):
    error = '<p class="login-error">用户名或密码错误</p>' if failed else ""
    return (f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>登录 · 小剧场监控台</title>
<link rel="stylesheet" href="{ROOT}/static/app.css"></head><body class="login-body"><main class="login">
<h1>小剧场监控台</h1>{error}<form method="post" action="{ROOT}/login">
<label>用户名<input name="username" autocomplete="username" required></label>
<label>密码<input type="password" name="password" autocomplete="current-password" required></label>
<button>登录</button></form></main></body></html>""")


def _app_page(user):
    return (f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>AI 调用监控台</title>
<link rel="stylesheet" href="{ROOT}/static/app.css"></head>
<body data-user="{escape(user, quote=True)}"><div id="app"></div>
<script src="{ROOT}/static/app.js"></script></body></html>""")


def _static(handler, name):
    path = (STATIC / name).resolve()
    if path.parent != STATIC.resolve() or path.suffix not in STATIC_TYPES or not path.is_file():
        return _json(handler, 404, {"error": "not found"})
    _send(handler, 200, path.read_bytes(), STATIC_TYPES[path.suffix])


def _read_body(handler, limit=65536):
    size = int(handler.headers.get("Content-Length", 0))
    if size < 0 or size > limit:
        raise ValueError("请求过大")
    return handler.rfile.read(size)


def dispatch(handler, parsed, method):
    user, password, secret = bug_views.credentials()
    path = parsed.path.rstrip("/") or ROOT
    if path.startswith(ROOT + "/static/"):
        return _static(handler, path[len(ROOT) + 8:])
    # 公开只读热更接口：供 Unity 客户端后台静默拉取提示词清单与压缩包（无需管理员登录 Cookie）
    if path == ROOT + "/prompts/manifest" and method == "GET":
        q = {k: v[-1] for k, v in parse_qs(parsed.query, max_num_fields=10).items()}
        uid = q.get("uid") or handler.headers.get("X-User-ID") or ""
        return _json(handler, 200, theater_prompts.resolve_manifest(q.get("contract", "1"), uid))
    if path.startswith(ROOT + "/prompts/") and method == "GET":
        blob = theater_prompts.read_bundle_bytes(path[len(ROOT) + 9:])
        if blob is None:
            return _json(handler, 404, {"error": "bundle not found"})
        return _send(handler, 200, blob, "application/octet-stream",
                     {"Cache-Control": "public, max-age=31536000, immutable"})
    if path == ROOT + "/login" and method == "POST":
        form = {k: v[-1] for k, v in parse_qs(_read_body(handler, 4096).decode(), max_num_fields=5).items()}
        ok = hmac.compare_digest(form.get("username", ""), user) and hmac.compare_digest(form.get("password", ""), password)
        if not ok:
            return _html(handler, 401, _login_page(True))
        return _send(handler, 303, b"", "text/plain", {"Location": ROOT, "Set-Cookie": _cookie(_token(secret))})
    if path == ROOT + "/logout":
        return _send(handler, 303, b"", "text/plain", {"Location": ROOT, "Set-Cookie": _cookie("")})
    if not _valid(handler.headers.get("Cookie", ""), secret):
        if path.startswith(ROOT + "/api/"):
            return _json(handler, 401, {"error": "请先登录"})
        return _html(handler, 200, _login_page())
    if path == ROOT:
        return _html(handler, 200, _app_page(user))
    query = {k: v[-1] for k, v in parse_qs(parsed.query, max_num_fields=20).items()}
    if path.startswith(ROOT + "/api/cost/"):
        return _cost_api(handler, path[len(ROOT) + 10:], query)
    if path.startswith(catgen_chars.THUMB_URL) and method == "GET":
        # a player's character, as catgen drew it (deploy/nas/catgen_chars_sync.py); behind the same sign-in
        file = catgen_chars.thumb_path(path[len(catgen_chars.THUMB_URL):])
        if file is None:
            return _json(handler, 404, {"error": "没有这张图"})
        return _send(handler, 200, file.read_bytes(), "image/webp", {"Cache-Control": "private, max-age=86400"})
    if path.startswith(catgen_chars.CAT_URL) and method == "GET":
        # a cat's face: the game's head icon for its breed (deploy/build_cat_heads.py)
        file = catgen_chars.cat_head_path(path[len(catgen_chars.CAT_URL):])
        if file is None:
            return _json(handler, 404, {"error": "没有这张图"})
        return _send(handler, 200, file.read_bytes(), "image/webp", {"Cache-Control": "private, max-age=86400"})
    with closing(theater_store.connect()) as db:
        if path == ROOT + "/api/list":
            return _json(handler, 200, theater_store.list_calls(db, query, min(500, int(query.get("limit") or 200))))
        if path == ROOT + "/api/sessions":
            return _json(handler, 200, theater_store.list_sessions(db, query))
        if path == ROOT + "/api/player_chars":
            uid = query.get("user_id") or ""
            if not uid:
                return _json(handler, 400, {"error": "缺少 user_id"})
            return _json(handler, 200, catgen_chars.player_chars(db, catgen_chars.load(), uid, theater_store._sessions_of))
        if path == ROOT + "/api/facets":
            return _json(handler, 200, theater_store.facets(db, query.get("area") or None))
        if path == ROOT + "/api/stats":
            return _json(handler, 200, theater_store.stats(db, max(1, min(90, int(query.get("days") or 7))),
                                                                query.get("area") or None))
        m = re.fullmatch(ROOT + r"/api/call/([0-9a-f]{16})", path)
        if m and method == "GET":
            call = theater_store.get_call(db, m.group(1))
            return _json(handler, 200, call) if call else _json(handler, 404, {"error": "没有这条调用"})
        m = re.fullmatch(ROOT + r"/api/label/([0-9a-f]{16})", path)
        if m and method == "POST":
            if handler.headers.get_content_type() != "application/json":
                raise ValueError("需要 JSON")
            body = json.loads(_read_body(handler) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("需要 JSON 对象")
            call = theater_store.save_label(db, m.group(1), user, body.get("verdict", ""), body.get("tags"),
                                            body.get("note"), body.get("line"), body.get("starred"))
            return _json(handler, 200, call)
    return _json(handler, 404, {"error": "not found"})


_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(query, key):
    value = query.get(key) or llm_ledger.bj_today()
    if not _DAY.fullmatch(value):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    return value


def _cost_api(handler, name, query):
    """The cost overview (`?tab=cost`): read-only views of the ledger."""
    dev = query.get("dev") if query.get("dev") in ("0", "1", "all") else "0"
    with closing(llm_ledger.connect()) as db:
        if name == "summary":
            return _json(handler, 200, llm_ledger.summary(db, max(7, min(90, int(query.get("days") or 30))), dev))
        if name == "kinds":
            start, end = _day(query, "start"), _day(query, "end")
            if start > end:
                raise ValueError("开始日期晚于结束日期")
            return _json(handler, 200, llm_ledger.kinds(db, start, end, dev))
        if name == "players":
            return _json(handler, 200, llm_ledger.players(db, _day(query, "day"), dev))
        if name == "timeline":
            user = query.get("user_id") or ""
            if not user or len(user) > 120:
                raise ValueError("需要玩家 id")
            return _json(handler, 200, llm_ledger.timeline(db, user, _day(query, "day")))
        if name == "anomalies":
            return _json(handler, 200, {"items": llm_ledger.anomalies(db, _day(query, "day"), dev)})
    return _json(handler, 404, {"error": "not found"})


def serve(handler, method="GET"):
    parsed = urlsplit(handler.path)
    if parsed.path != ROOT and not parsed.path.startswith(ROOT + "/"):
        return False
    try:
        dispatch(handler, parsed, method)
    except KeyError:
        _json(handler, 404, {"error": "没有这条调用"})
    except (ValueError, json.JSONDecodeError) as exc:
        _json(handler, 400, {"error": str(exc)})
    except (OSError, sqlite3.Error) as exc:
        handler.log_error("Theater board unavailable: %s", type(exc).__name__)
        _json(handler, 503, {"error": "监控台暂时不可用"})
    return True
