"""Authenticated HTML interface for the PawFishing Router bug workflow."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from html import escape
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import bug_store
import bug_feishu

ROOT = "/bugs"
COOKIE = "router_bug_session"
MAX_AGE = 8 * 3600
BUG_PATH = re.compile(r"/bugs/(BUG-[0-9]{1,16})")
STATES = bug_store.STATUSES
PRIORITIES = bug_store.PRIORITIES
BEIJING = timezone(timedelta(hours=8))
REFRESH_SECONDS = 60
BOARD_POLICY = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"


def credentials():
    path = os.getenv("BUG_ADMIN_CREDENTIALS", "/run/secrets/bug_admin.json")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    user, password, secret = (data[key] for key in ("username", "password", "secret"))
    if not all(isinstance(item, str) and item for item in (user, password, secret)):
        raise ValueError("Invalid board credentials")
    if len(secret) < 32 or len(password) < 12:
        raise ValueError("Board credentials too short")
    return user, password, secret.encode()


def signature(secret, value):
    return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()


def issue_token(secret):
    seed = f"{int(time.time()) + MAX_AGE}.{secrets.token_hex(16)}"
    return f"{seed}.{signature(secret, seed)}"


def valid_token(header, secret):
    try:
        cookies = SimpleCookie(header or "")
        value = cookies[COOKIE].value
        if not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{32}\.[a-f0-9]{64}", value):
            return ""
        expires, _, signed = value.split(".")
        if int(expires) <= time.time():
            return ""
        return value if hmac.compare_digest(signature(secret, value.rsplit(".", 1)[0]), signed) else ""
    except (CookieError, KeyError, ValueError):
        return ""


def local_return(value):
    if re.search(r"[\x00-\x20\x7f\\]", value):
        return ROOT
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        return ROOT
    if parsed.path == ROOT or BUG_PATH.fullmatch(parsed.path):
        return parsed.path + ("?" + parsed.query if parsed.query else "")
    return ROOT


def e(value):
    return escape(str(value) if value is not None else "", quote=True)


def beijing_time(value):
    if not value:
        return "—"
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(BEIJING).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    except (ValueError, OverflowError):
        return "—"


INDEX_REFRESH = """(() => {
  const selectors = ["#bug-ingest", "#bug-sync", "#bug-list"];
  async function refresh() {
    try {
      if (document.hidden) return;
      const response = await fetch(location.pathname + location.search, { redirect: "error" });
      if (!response.ok || document.hidden) return;
      const updated = new DOMParser().parseFromString(await response.text(), "text/html");
      for (const selector of selectors) {
        const current = document.querySelector(selector);
        const next = updated.querySelector(selector);
        if (!next || current.querySelector(":focus-visible")) continue;
        const openCards = new Set(Array.from(current.querySelectorAll("[data-bug] details[open]"),
          details => details.closest("[data-bug]").dataset.bug));
        for (const details of next.querySelectorAll("[data-bug] details")) {
          details.open = openCards.has(details.closest("[data-bug]").dataset.bug);
        }
        if (!current.isEqualNode(next)) current.replaceWith(next);
      }
    } catch {
      // Keep the current list if the network fails or the session expires.
    } finally {
      setTimeout(refresh, %d);
    }
  }
  setTimeout(refresh, %d);
})();""" % (REFRESH_SECONDS * 1000, REFRESH_SECONDS * 1000)
INDEX_SCRIPT_HASH = base64.b64encode(hashlib.sha256(INDEX_REFRESH.encode()).digest()).decode()


STYLE = """
*{box-sizing:border-box}
:root{font:15px/1.5 'Source Sans 3',system-ui,sans-serif;color:#192e36;background:#f5f7f7}
body{max-width:1720px;margin:0 auto;padding:24px clamp(16px,3vw,56px) 48px}
header,nav,.filters,.actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{justify-content:space-between;margin-bottom:24px}h1{font-size:26px;margin:4px 0}h2{font-size:18px;margin:0 0 12px}
a{color:#006957;text-underline-offset:3px}section,details,form.panel{background:white;border:1px solid #cedbd7;border-radius:9px;padding:16px;margin:12px 0}
.filters{align-items:end}label{display:grid;gap:4px;color:#3c575d;font-size:13px}
input,select,textarea,button{font:inherit;padding:7px 9px;border:1px solid #aabcb6;border-radius:4px;background:#fff;color:#19332e;max-width:100%}
button{cursor:pointer;background:#09644f;color:white;border-color:#09644f}summary{cursor:pointer;font-weight:650}
.tablewrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #dfebe6;vertical-align:top}
th{white-space:nowrap;background:#edf4f0}td{max-width:36em;overflow-wrap:anywhere}
pre{font:13px/1.5 ui-monospace,monospace;overflow-wrap:anywhere;white-space:pre-wrap;margin:0}
small,.muted{color:#50686b}.notice{color:#873000}.error{color:#9c2830}
dl{display:grid;grid-template-columns:max-content 1fr;gap:5px 18px}dd{margin:0;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px}
.stack{display:grid;gap:10px}.count{white-space:nowrap}.login{max-width:380px;margin:12vh auto}
.mobile-only{display:none}
@media(max-width:800px){
  body{padding:14px 12px 36px;overflow-wrap:anywhere}
  h1{font-size:22px}header{margin-bottom:12px}
  section,details,form.panel{padding:12px}
  input,select,textarea,button{min-height:44px;font-size:16px;min-width:0}
  .filters{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
  .filters a{padding:10px}.filters label,.grid label{min-width:0}
  dl{grid-template-columns:max-content minmax(0,1fr);gap:5px 12px}
  .mobile-only{display:block}.desktop-list{display:none}
  .tablewrap table,.tablewrap tbody,.tablewrap tr{display:block}
  .tablewrap thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  .tablewrap tr{padding:8px 0;border-top:1px solid #cedbd7}
  .tablewrap td{display:grid;grid-template-columns:5em minmax(0,1fr);gap:10px;
    border:0;padding:3px 0;max-width:none}
  .tablewrap td::before{content:attr(data-label);color:#50686b}
  .bug-card{padding:14px 0;border-top:1px solid #cedbd7}
  .bug-card:first-child{margin-top:10px}
  .bug-card h3{font-size:17px;line-height:1.45;margin:6px 0}
  .bug-card h3 a{color:inherit;text-decoration:none;display:block}
  .bug-meta{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .bug-meta span{font-size:13px;padding:2px 8px;border-radius:4px;background:#edf4f0}
  .bug-card details{border:0;margin:0;padding:0}
  .bug-card summary{color:#006957;font-size:14px;padding:10px 0}
  .bug-card dl{margin:0}
}
"""


def page(title, content, status=200, *, auto_refresh=False):
    policy = BOARD_POLICY
    if auto_refresh:
        content += f"<script>{INDEX_REFRESH}</script>"
        policy += f"; script-src 'sha256-{INDEX_SCRIPT_HASH}'; connect-src 'self'"
    body = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} · Router</title>
<style>{STYLE}</style></head><body>{content}</body></html>"""
    return status, body.encode("utf-8"), {"Content-Security-Policy": policy}


def redirect(url, cookie=None):
    headers = {"Location": url}
    if cookie is not None:
        headers["Set-Cookie"] = (f"{COOKIE}={cookie}; Path=/bugs; Max-Age={MAX_AGE if cookie else 0}; "
                                 "Secure; HttpOnly; SameSite=Lax")
    return 303, b"", headers


def send(handler, response):
    status, body, headers = response
    handler.send_response(status)
    for key, value in headers.items():
        handler.send_header(key, value)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    if "Content-Security-Policy" not in headers:
        handler.send_header("Content-Security-Policy", BOARD_POLICY)
    handler.end_headers()
    handler.wfile.write(body)


def read_form(handler):
    size = int(handler.headers.get("Content-Length", 0))
    if size < 0 or size > 32768:
        raise ValueError("表单过大")
    if handler.headers.get_content_type() != "application/x-www-form-urlencoded":
        raise ValueError("表单格式错误")
    return {k: v[-1] for k, v in parse_qs(handler.rfile.read(size).decode(), keep_blank_values=True, max_num_fields=30).items()}


def hidden(name, value):
    return f'<input type="hidden" name="{e(name)}" value="{e(value)}">'


def login_page(target, failed=False):
    message = '<p class="error">用户名或密码错误</p>' if failed else ""
    return page("登录", f'<main class="login"><h1>Router Bug 看板</h1>{message}'
                f'<form method="post" action="/bugs/login" class="panel stack">{hidden("next", target)}'
                '<label>用户名<input name="username" autocomplete="username" required></label>'
                '<label>密码<input type="password" name="password" autocomplete="current-password" required></label>'
                '<button>登录</button></form></main>', 401 if failed else 200)


def field(name, label, value="", options=None, empty=None, required=False):
    attrs = f'name="{e(name)}"' + (" required" if required else "")
    if options is None:
        control = f'<input {attrs} value="{e(value)}">'
    else:
        choices = ([("", empty)] if empty is not None else []) + [(i, i) for i in options]
        control = f'<select {attrs}>' + "".join(
            f'<option value="{e(key)}"{" selected" if key == value else ""}>{e(text)}</option>'
            for key, text in choices) + "</select>"
    return f"<label>{e(label)}{control}</label>"


def table(headers, rows):
    return ('<div class="tablewrap"><table><thead><tr>' + ''.join(f'<th>{e(h)}</th>' for h in headers)
            + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td data-label="{e(label)}">{cell}</td>' for label, cell in zip(headers, row))
                                              + '</tr>' for row in rows) + '</tbody></table></div>')


def mobile_bug_card(row):
    link = f'/bugs/{e(row["id"])}'
    return (f'<article class="bug-card" data-bug="{e(row["id"])}"><div class="bug-meta">{board_link(row["id"])}'
            f'<span>{e(row["priority"])}</span><span>{e(row["status"])}</span></div>'
            f'<h3><a href="{link}">{e(row["title"])}</a></h3>'
            f'<small>{e(row["channels"])} · {e(row["reports"])} 份报告</small>'
            '<details><summary>查看报错与版本</summary>' + labeled([
                ("代表报错", row["message"]), ("模块", row["module"]), ("版本", row["versions"]),
                ("玩家", row["players"]), ("会话", row["sessions"]), ("首次发生（北京时间）", beijing_time(row["first_seen"])),
                ("最近发生（北京时间）", beijing_time(row["last_seen"]))]) + '</details></article>')


def board_link(ident):
    return f'<a href="/bugs/{e(ident)}">{e(ident)}</a>'


def pager(query, name, total, size=50):
    try:
        index = max(1, int(query.get(name, "1")))
    except ValueError:
        index = 1
    pages = max(1, (total + size - 1) // size)
    index = min(index, pages)
    links = []
    for number, label in ((index - 1, "上一页"), (index + 1, "下一页")):
        if 1 <= number <= pages:
            links.append(f'<a href="?{e(urlencode({**query,name:number}))}">{label}</a>')
    html = f'<nav><small>共 {total} 项 · 第 {index}/{pages} 页</small>{" ".join(links)}</nav>'
    return slice((index - 1) * size, index * size), html


def header(title, csrf):
    return (f'<header><h1>{e(title)}</h1><nav><a href="/bugs">Bug 列表</a>'
            f'<form action="/bugs/logout" method="post">{hidden("csrf",csrf)}<button>退出登录</button></form></nav></header>')


def index_page(db, query, csrf):
    health = bug_store.health(db)
    releases, ingest = health["releases"], health["ingest"]
    latest = query.get("scope", "latest") != "all"
    filters = {key: query[key] for key in ("channel", "version", "player", "session", "priority", "module", "status", "q") if query.get(key)}
    records = bug_store.list_bugs(db, latest=latest, **filters)
    area, pages = pager(query, "page", len(records))
    release_rows = [[e(row.get("channel")), e(row.get("version") or "未知"),
                     "已确认" if row.get("confirmed") else "版本待确认",
                     e(row.get("evidence") or "—"), e(row.get("checked_at") or "—"),
                     e(row.get("reports", 0)) if row.get("confirmed") and ingest.get("status") == "ok" else "待核实"]
                    for row in releases]
    summary = e(ingest.get("status") or "等待首次采集")
    last_success = e(ingest.get("last_success") or "尚无记录")
    issue = f'<span class="notice">{e(ingest.get("error"))}</span>' if ingest.get("error") else ""
    content = header("Router Bug 看板", csrf)
    content += '<nav class="mobile-only"><a href="#bug-list">跳到 Bug 列表</a></nav>'
    content += f'<section id="bug-ingest"><h2>公开版本与采集</h2><p>最近成功采集 {last_success} · {summary} {issue}</p>'
    if ingest.get('coverage'):
        content += f'<p class="muted">{e(ingest["coverage"])}</p>'
    content += table(("渠道", "公开包", "确认状态", "确认依据", "核对时间", "报告数"), release_rows) + "</section>"
    content += sync_summary(bug_feishu.status(db))
    content += '<form class="panel filters" action="/bugs" method="get">'
    content += ('<label>范围<select name="scope"><option value="latest">各渠道最新公开包</option>'
                f'<option value="all"{" selected" if not latest else ""}>全部历史版本</option></select></label>')
    channels = [row["channel"] for row in releases]
    for name, label, options in (("channel","渠道",channels), ("version","完整版本",None),
                                 ("status","状态",STATES), ("priority","优先级",PRIORITIES),
                                 ("module","模块",None), ("player","玩家 ID",None), ("session","会话 ID",None), ("q","编号或标题",None)):
        content += field(name, label, query.get(name, ""), options, empty="全部")
    content += '<button>筛选</button><a href="/bugs">重置</a></form>'
    rows = []
    for row in records[area]:
        title = f'{board_link(row["id"])}<br><strong>{e(row["title"])}</strong>'
        rows.append([title, e(row["priority"]), e(row["status"]), e(row["module"]),
                     e(row["message"]), e(row["channels"]), e(row["versions"]),
                     e(row["players"]), e(row["sessions"]), e(row["reports"]),
                     beijing_time(row["first_seen"]), beijing_time(row["last_seen"])])
    content += f'<section id="bug-list"><h2>Bug 列表</h2><p class="muted">每 {REFRESH_SECONDS} 秒自动刷新</p>' + pages
    if records:
        content += '<div class="mobile-only">' + "".join(mobile_bug_card(row) for row in records[area]) + "</div>"
        content += '<div class="desktop-list">' + table(("Bug","优先级","状态","模块","代表报错","渠道","版本","玩家","会话","报告","首次发生（北京时间）","最近发生（北京时间）"), rows) + "</div>"
    else:
        content += "<p>当前范围没有匹配的 Bug。</p>"
    return page("Bug 列表", content + "</section>", auto_refresh=True)


def sync_summary(sync):
    url = os.getenv("BUG_FEISHU_URL") or sync.get("url")
    link = ""
    if url:
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname and parsed.hostname.endswith((".feishu.cn", ".larksuite.com")):
            link = f'<a href="{e(url)}">打开飞书多维表格</a>'
    last_success = e(sync.get("last_success") or "尚无记录")
    pending = e(sync.get("pending", "未知"))
    error = f'<p class="notice">{e(sync["last_error"])}</p>' if sync.get("last_error") else ""
    return f'<section id="bug-sync"><h2>飞书同步</h2><nav>最近成功 {last_success} · 待同步 {pending} {link}</nav>{error}</section>'


def labeled(items):
    return '<dl>' + ''.join(f'<dt>{e(label)}</dt><dd>{e(value) if value not in (None, "") else "—"}</dd>'
                             for label, value in items) + '</dl>'


EDIT_FIELDS = (("title","标题"), ("module","模块"), ("priority","优先级"), ("reason","研判理由"),
               ("owner","负责人"), ("branch","修复分支"), ("commit_sha","修复提交"), ("evidence","验收证据"),
               ("merge_state","合入状态"), ("release_state","渠道发布状态"))


def start_form(ident, csrf, revision, action):
    return (f'<form class="stack" action="/bugs/{e(ident)}" method="post">' + hidden("csrf", csrf)
            + hidden("revision", revision) + hidden("action", action))


def workflow_forms(row, csrf):
    ident = row["id"]
    def start(action):
        return start_form(ident, csrf, row["revision"], action)

    if row.get("merged_into"):
        return ""
    html = '<details><summary>编辑任务与验收记录</summary>' + start("edit") + '<div class="grid">'
    for name, label in EDIT_FIELDS:
        html += field(name, label, row.get(name, ""), PRIORITIES if name == "priority" else None)
    html += '</div><button>保存记录</button></form></details>'
    transitions = [state for state in STATES if state in bug_store.TRANSITIONS[row["status"]]]
    html += '<details><summary>更新处理状态</summary>' + start("transition") + '<div class="grid">'
    html += field("status", "下一状态", "", transitions, empty="请选择", required=True)
    for name, label in EDIT_FIELDS:
        if name in {"reason", "owner", "branch", "commit_sha", "evidence"}:
            html += field(name, label, row.get(name, ""))
    html += '</div><button>更新状态</button></form></details>'
    for action, caption, key, label in (("merge", "归并到其他 Bug", "target", "目标 Bug 编号"),
                                       ("published", "确认含修复的发布包", "version", "完整包版本")):
        if action == "published" and row["status"] != "已修复":
            continue
        html += (f'<details><summary>{caption}</summary>' + start(action)
                 + field(key, label, required=True) + field("reason","依据", required=True)
                 + f'<button>{caption}</button></form></details>')
    return html


def detail_page(row, query, csrf):
    ident = row["id"]
    html = header(ident, csrf) + f'<section><h2>{e(row["title"])}</h2>'
    if row.get("merged_into"):
        html += f'<p>已归并到 {board_link(row["merged_into"])}</p>'
    html += labeled([("状态",row["status"]), ("优先级",row["priority"]), ("模块",row["module"]),
                     ("代表报错",row["message"]), ("渠道",row["channels"]), ("受影响版本",row["versions"]),
                     ("玩家数",row["players"]), ("匿名报告",row["anonymous"]), ("会话数",row["sessions"]),
                     ("报告数",row["reports"]), ("首次发生（北京时间）",beijing_time(row["first_seen"])),
                     ("最近发生（北京时间）",beijing_time(row["last_seen"]))])
    html += '</section><section><h2>研判与修复</h2>'
    html += labeled([(label,row.get(key)) for key,label in EDIT_FIELDS if key not in {"title","module","priority"}])
    html += workflow_forms(row, csrf) + '</section><section><h2>报告样本</h2>'
    samples = row.get("samples", [])
    area, pages = pager(query, "sample_page", len(samples), size=20)
    html += pages
    for sample in samples[area]:
        html += '<details><summary>' + e(sample["occurred"] or sample["received"]) + ' · ' + e(sample["message"]) + '</summary>'
        html += labeled([("渠道",sample["channel"]),("版本",sample["version"]),("玩家 ID",sample["player"]),
                         ("会话 ID",sample["session"]),("来源",sample["source"]),("发生时间",sample["occurred"]),
                         ("接收时间",sample["received"]),("样本编号",sample["key"])])
        html += f'<h3>调用栈</h3><pre>{e(sample["stack"] or "未采集")}</pre>'
        html += '<h3>上下文</h3><pre>' + e(json.dumps(sample.get("context") or {}, ensure_ascii=False, indent=2)) + '</pre>'
        if not row.get("merged_into") and len(samples) > 1:
            html += ('<details><summary>将此样本拆为独立 Bug</summary>' + start_form(ident, csrf, row["revision"], "split")
                     + hidden("sample",sample["key"]) + field("reason","拆分依据",required=True)
                     + '<button>拆分样本</button></form></details>')
        html += '</details>'
    html += '</section><section><h2>操作历史</h2>'
    html += table(("时间","操作者","操作","说明"), [[e(item.get(k)) for k in ("at","actor","action","detail")]
                                                 for item in row.get("history",[])])
    return page(ident, html + '</section>')


def dispatch(handler, parsed):
    user, password, secret = credentials()
    query = {k: v[-1] for k, v in parse_qs(parsed.query, max_num_fields=30).items()}
    token = valid_token(handler.headers.get("Cookie"), secret)
    if parsed.path == "/bugs/login":
        if handler.command == "POST":
            form = read_form(handler)
            target = local_return(form.get("next", ROOT))
            if (hmac.compare_digest(form.get("username", "").encode(), user.encode())
                    and hmac.compare_digest(form.get("password", "").encode(), password.encode())):
                return redirect(target, issue_token(secret))
            return login_page(target, failed=True)
        target = local_return(query.get("next", ROOT))
        return redirect(target) if token else login_page(target)
    if not token:
        return redirect("/bugs/login?" + urlencode({"next":local_return(handler.path)}))
    csrf = signature(secret, "form:" + token)
    match = BUG_PATH.fullmatch(parsed.path)
    if handler.command == "POST":
        form = read_form(handler)
        if not hmac.compare_digest(form.pop("csrf", "").encode(), csrf.encode()):
            return page("请求无效", "<p>表单已失效，请刷新详情页。</p>", 403)
        if parsed.path == "/bugs/logout":
            return redirect("/bugs/login", "")
        if match:
            ident = match.group(1)
            action = form.pop("action","")
            allowed = {
                "edit": {key for key,_ in EDIT_FIELDS},
                "transition": {"status","reason","owner","branch","commit_sha","evidence"},
                "published": {"version","reason"}, "merge": {"target","reason"}, "split": {"sample","reason"}
            }
            revision = int(form.pop("revision",""))
            if action not in allowed or set(form) - allowed[action]:
                raise ValueError("任务操作无效")
            with closing(bug_store.connect()) as db:
                bug_store.update_bug(db, ident, action, user, revision=revision, **form)
            return redirect("/bugs/" + ident)
    elif parsed.path in (ROOT, ROOT + "/") or match:
        with closing(bug_store.connect()) as db:
            if not match:
                return index_page(db, query, csrf)
            row = bug_store.get_bug(db, match.group(1))
            if row:
                return detail_page(row, query, csrf)
    return page("页面不存在", '<p>没有找到此 Bug 或页面。<a href="/bugs">返回列表</a></p>', 404)


def serve(handler):
    parsed = urlsplit(handler.path)
    if parsed.path != ROOT and not parsed.path.startswith(ROOT + "/"):
        return False
    try:
        response = dispatch(handler, parsed)
    except (KeyError, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        # Internal errors can contain filesystem paths or fields from individual reports.
        handler.log_error("Bug board unavailable: %s", type(exc).__name__)
        response = page("暂时不可用", "<p>Bug 看板暂时不可用。</p>", 503)
    except ValueError as exc:
        response = page("无法保存", f'<p class="error">{e(exc)}</p><a href="{e(local_return(handler.path))}">重新打开页面</a>', 400)
    send(handler, response)
    return True
