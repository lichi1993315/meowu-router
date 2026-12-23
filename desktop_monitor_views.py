"""《喵呜桌面伙伴》独立数据监控台 HTTP 视图与 JSON API（挂载路径：/desktop）。

与 /theater（theater_views.py）保持一致的安全模型与部署架构：
- 复用 BUG_ADMIN_CREDENTIALS (/run/secrets/bug_admin.json) 管理员账号密码，无需另建凭据；
- 独立签发 Path=/desktop 的 HttpOnly / Secure / SameSite=Strict 登录 Cookie；
- 严格 CSP（script-src 'self'，零外部 CDN 依赖、零内联脚本）；
- 全链路只读访问 conversations.db，提供总览留存、功能偏好、受阻摩擦、玩家回放与 Markdown 报告导出。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import desktop_monitor_store as store

ROOT = "/desktop"
COOKIE = "router_desktop_session"
MAX_AGE = 12 * 3600
STATIC = Path(__file__).resolve().parent / "desktop_static"
STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


def _credentials():
    """读取与 /bugs、/theater 共用的 Router 管理员凭据文件（跨 Linux/Windows 无 fcntl 依赖）。"""
    path = os.getenv("BUG_ADMIN_CREDENTIALS", "/run/secrets/bug_admin.json")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    user, password, secret = (data[key] for key in ("username", "password", "secret"))
    if not all(isinstance(item, str) and item for item in (user, password, secret)):
        raise ValueError("Invalid board credentials")
    if len(secret) < 32 or len(password) < 12:
        raise ValueError("Board credentials too short")
    return user, password, secret.encode("utf-8")


def _signature(secret: bytes, value: str) -> str:
    """使用 HMAC-SHA256 签发或校验会话签名。"""
    return hmac.new(secret, value.encode("utf-8"), hashlib.sha256).hexdigest()


def _token(secret: bytes) -> str:
    """生成带过期时间戳与 HMAC-SHA256 签名的会话令牌。"""
    seed = f"{int(time.time()) + MAX_AGE}.{secrets.token_hex(16)}"
    return f"{seed}.{_signature(secret, seed)}"


def _valid(header: str, secret: bytes) -> bool:
    """校验请求 Cookie 中的监控台会话签名与有效期。"""
    try:
        value = SimpleCookie(header or "")[COOKIE].value
        if not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{32}\.[a-f0-9]{64}", value):
            return False
        expires, _, signed = value.split(".")
        return int(expires) > time.time() and hmac.compare_digest(
            _signature(secret, value.rsplit(".", 1)[0]),
            signed,
        )
    except (CookieError, KeyError, ValueError):
        return False


def _cookie(value: str) -> str:
    """构造严格作用域限定在 /desktop 的 Set-Cookie 头。"""
    return f"{COOKIE}={value}; Path={ROOT}; Max-Age={MAX_AGE if value else 0}; Secure; HttpOnly; SameSite=Strict"


def _send(handler, status: int, body: bytes, content_type: str, headers=None) -> None:
    """统一写出 HTTP 响应并注入安全响应头与 CSP。"""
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


def _json(handler, status: int, data) -> None:
    """输出 UTF-8 JSON 响应。"""
    _send(handler, status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")


def _html(handler, status: int, html: str, headers=None) -> None:
    """输出 UTF-8 HTML 页面响应。"""
    _send(handler, status, html.encode("utf-8"), "text/html; charset=utf-8", headers)


def _login_page(failed: bool = False) -> str:
    """渲染与 /theater 视觉统一的管理员登录页。"""
    error = '<p class="login-error">用户名或密码错误</p>' if failed else ""
    return (
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>登录 · 喵呜桌面数据监控台</title>'
        f'<link rel="stylesheet" href="{ROOT}/static/app.css"></head>'
        f'<body class="login-body"><main class="login">'
        f'<h1>喵呜桌面监控台</h1><p class="login-sub">使用 Router 管理员凭据登录查看实时行为统计</p>'
        f'{error}<form method="post" action="{ROOT}/login">'
        f'<label>用户名<input name="username" autocomplete="username" required></label>'
        f'<label>密码<input type="password" name="password" autocomplete="current-password" required></label>'
        f'<button type="submit">登录监控台</button></form></main></body></html>'
    )


def _app_page(user: str) -> str:
    """渲染单页应用宿主壳（零内联脚本，所有逻辑位于 /desktop/static/app.js）。"""
    return (
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>喵呜桌面伙伴 · 数据监控台</title>'
        f'<link rel="stylesheet" href="{ROOT}/static/app.css"></head>'
        f'<body data-user="{escape(user, quote=True)}"><div id="app"></div>'
        f'<script src="{ROOT}/static/app.js"></script></body></html>'
    )


def _static(handler, name: str) -> None:
    """安全返回 desktop_static 目录下的受控静态资源（严格阻止路径穿越）。"""
    path = (STATIC / name).resolve()
    if path.parent != STATIC.resolve() or path.suffix not in STATIC_TYPES or not path.is_file():
        return _json(handler, 404, {"error": "not found"})
    _send(handler, 200, path.read_bytes(), STATIC_TYPES[path.suffix], {"Cache-Control": "no-cache"})


def _read_body(handler, limit: int = 8192) -> bytes:
    """按上限安全读取 POST 表单体。"""
    size = int(handler.headers.get("Content-Length", 0))
    if size < 0 or size > limit:
        raise ValueError("请求体大小超出限制")
    return handler.rfile.read(size)


def dispatch(handler, parsed, method: str) -> None:
    """分派 /desktop 路径下的登录、静态资源与全部监控 JSON API。"""
    user, password, secret = _credentials()
    path = parsed.path.rstrip("/") or ROOT

    # 静态样式与脚本（登录页也需加载 app.css）
    if path.startswith(ROOT + "/static/") and method == "GET":
        return _static(handler, path[len(ROOT) + 8 :])

    # 管理员表单登录与登出
    if path == ROOT + "/login" and method == "POST":
        form = {k: v[-1] for k, v in parse_qs(_read_body(handler, 4096).decode("utf-8", errors="replace"), max_num_fields=5).items()}
        ok = hmac.compare_digest(form.get("username", ""), user) and hmac.compare_digest(form.get("password", ""), password)
        if not ok:
            return _html(handler, 401, _login_page(True))
        return _send(handler, 303, b"", "text/plain", {"Location": ROOT, "Set-Cookie": _cookie(_token(secret))})

    if path == ROOT + "/logout":
        return _send(handler, 303, b"", "text/plain", {"Location": ROOT, "Set-Cookie": _cookie("")})

    # 统一鉴权守卫：API 返回 401 JSON，页面返回登录表单
    if not _valid(handler.headers.get("Cookie", ""), secret):
        if path.startswith(ROOT + "/api/"):
            return _json(handler, 401, {"error": "请先登录"})
        return _html(handler, 200, _login_page())

    if path == ROOT and method == "GET":
        return _html(handler, 200, _app_page(user))

    if method != "GET":
        return _json(handler, 405, {"error": "仅支持只读查询"})

    query = {k: v[-1] for k, v in parse_qs(parsed.query, max_num_fields=24).items()}

    if path == ROOT + "/api/facets":
        return _json(handler, 200, store.get_facets())

    filters = store.parse_filters(query)

    if path == ROOT + "/api/overview":
        return _json(handler, 200, store.get_overview(filters))

    if path == ROOT + "/api/features":
        return _json(handler, 200, store.get_features(filters))

    if path == ROOT + "/api/players":
        limit = int(query.get("limit") or 80)
        return _json(
            handler,
            200,
            store.get_players(
                filters,
                search=query.get("q") or "",
                sort=query.get("sort") or "last_seen",
                limit=limit,
            ),
        )

    if path == ROOT + "/api/sessions":
        limit = int(query.get("limit") or 80)
        return _json(
            handler,
            200,
            store.get_sessions(
                filters,
                player_id=query.get("player_id") or "",
                limit=limit,
            ),
        )

    if path == ROOT + "/api/export.md":
        md = store.build_markdown_report(filters)
        stamp = datetime.now(store.BEIJING_TZ).strftime("%Y%m%d_%H%M")
        fname = f"meowu-desktop-report-{stamp}.md"
        return _send(
            handler,
            200,
            md.encode("utf-8"),
            "text/markdown; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    if path.startswith(ROOT + "/api/session/"):
        sid = path[len(ROOT) + 13 :]
        if not SESSION_ID_RE.fullmatch(sid):
            return _json(handler, 400, {"error": "无效的 session_id"})
        limit = int(query.get("limit") or 400)
        detail = store.get_session_detail(sid, limit=limit)
        if detail is None:
            return _json(handler, 404, {"error": "未找到该会话"})
        return _json(handler, 200, detail)

    return _json(handler, 404, {"error": "not found"})


def serve(handler, method: str = "GET") -> bool:
    """挂载到 developer_admin.Handler 的总入口，命中 /desktop 前缀时接管响应。"""
    parsed = urlsplit(handler.path)
    if parsed.path != ROOT and not parsed.path.startswith(ROOT + "/"):
        return False
    try:
        dispatch(handler, parsed, method)
    except (ValueError, json.JSONDecodeError) as exc:
        _json(handler, 400, {"error": str(exc)})
    except (OSError, sqlite3.Error) as exc:
        handler.log_error("Desktop monitor unavailable: %s", type(exc).__name__)
        _json(handler, 503, {"error": "桌面数据监控台暂时不可用"})
    return True


class _StandaloneHandler(BaseHTTPRequestHandler):
    """独立调试/本地预览 HTTP 处理器（无需启动完整 developer_admin）。"""

    def do_GET(self):
        if not serve(self, "GET"):
            self.send_response(302)
            self.send_header("Location", ROOT)
            self.end_headers()

    def do_POST(self):
        if not serve(self, "POST"):
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="《喵呜桌面伙伴》独立监控台本地预览服务")
    parser.add_argument("--db", default=os.getenv("DB_PATH", "/app/data/conversations.db"), help="SQLite 数据库路径")
    parser.add_argument("--port", type=int, default=9096, help="监听端口（默认 9096）")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    args = parser.parse_args()
    os.environ["DB_PATH"] = args.db
    print(f"喵呜桌面数据监控台已启动: http://{args.host}:{args.port}{ROOT} (DB={args.db})")
    with ThreadingHTTPServer((args.host, args.port), _StandaloneHandler) as srv:
        srv.serve_forever()
