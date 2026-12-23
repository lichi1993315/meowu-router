"""《喵呜桌面伙伴》独立监控台 (/desktop) 端到端单元测试与 HTTP 鉴权验收。"""

import http.client
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
from urllib.parse import urlencode

import pytest

import desktop_monitor_store as store
import desktop_monitor_views as views
from lumina_analytics import accept_lumina_batch, ensure_lumina_schema

try:
    import developer_admin as _developer_admin
except ImportError:
    # Windows 本地环境缺少 Linux 专属 fcntl（bug_feishu 依赖）时回退使用独立 Handler
    _developer_admin = None


def _ev(session, seq, kind, at, *, player="p-1", eff=0.0, fg=None, afk=0.0, bg=0.0,
        where=None, data=None, tb="md-friends-1", platform="meowu_desktop",
        build="fda0178", internal=False, session_n=1):
    """构造完全符合 TelemetryService 与 lumina_analytics 契约的测试事件。"""
    return {
        "event_id": f"{session}:{seq}",
        "session_id": session,
        "player_id": player,
        "archive_id": f"arc-{player}",
        "session_n": session_n,
        "seq": seq,
        "type": kind,
        "t": at.isoformat().replace("+00:00", "Z"),
        "mono_ms": int(eff * 1000) + seq * 100,
        "eff_s": eff,
        "fg_s": eff if fg is None else fg,
        "afk_s": afk,
        "bg_s": bg,
        "build": build,
        "platform": platform,
        "tb": tb,
        "src": "win64",
        "internal": internal,
        "where": where or {"task": "desktop", "step": "free_play", "room": "desktop", "day": 1, "stage": None},
        "data": data or {},
        "v": 1,
    }


def _seed_sample_db(db_path: str) -> None:
    """灌入覆盖外部测试玩家、24h 回访、内部调试、全玩法事件与受阻报错的真实样本。"""
    with sqlite3.connect(db_path) as conn:
        ensure_lumina_schema(conn)
        conn.commit()

    old = datetime.now(timezone.utc) - timedelta(days=2)
    recent = datetime.now(timezone.utc) - timedelta(hours=2)

    # 玩家 1：完整走完 2 步引导 + 多功能深度体验 + 24h 后二次回访
    s1 = [
        _ev("sess-p1-a", 1, "boot", old, player="player-alpha-0001", data={"is_new_save": True, "os": "Windows", "screen_count": 2, "lang": "zh_CN"}),
        _ev("sess-p1-a", 2, "ready", old + timedelta(seconds=3), player="player-alpha-0001", data={"load_ms": 2800, "page_ms": 3000, "desktop_ocs": 1, "desktop_cats": 1}),
        _ev("sess-p1-a", 3, "first_input", old + timedelta(seconds=5), player="player-alpha-0001", eff=2.0, data={"after_ready_ms": 1900, "device": 1}),
        _ev("sess-p1-a", 4, "step_start", old + timedelta(seconds=6), player="player-alpha-0001", eff=3.0,
            where={"task": "tutorial", "step": "tut_1001_save_dressup", "room": "desktop", "day": 1},
            data={"task": "tutorial", "step": "tut_1001_save_dressup", "task_i": 0, "step_i": 0, "label": "入岛指引 · 1/6 初次试衣", "resumed": False}),
        _ev("sess-p1-a", 5, "panel", old + timedelta(seconds=10), player="player-alpha-0001", eff=7.0, data={"action": "open", "name": "wardrobe"}),
        _ev("sess-p1-a", 6, "wardrobe_action", old + timedelta(seconds=20), player="player-alpha-0001", eff=17.0, data={"action": "appearance_edit"}),
        _ev("sess-p1-a", 7, "wardrobe_action", old + timedelta(seconds=25), player="player-alpha-0001", eff=22.0, data={"action": "ai_gen_submit"}),
        _ev("sess-p1-a", 8, "wardrobe_action", old + timedelta(seconds=40), player="player-alpha-0001", eff=37.0, data={"action": "ai_gen_done"}),
        _ev("sess-p1-a", 9, "panel", old + timedelta(seconds=48), player="player-alpha-0001", eff=45.0,
            data={"action": "close", "name": "wardrobe", "dwell_s": 38.0, "had_action": True, "interacted": True}),
        _ev("sess-p1-a", 10, "step_done", old + timedelta(seconds=49), player="player-alpha-0001", eff=46.0,
            data={"task": "tutorial", "step": "tut_1001_save_dressup", "task_i": 0, "step_i": 0, "eff": 43.0, "resumed": False}),
        _ev("sess-p1-a", 11, "step_start", old + timedelta(seconds=50), player="player-alpha-0001", eff=47.0,
            where={"task": "tutorial", "step": "tut_1002_set_owner_topic", "room": "desktop", "day": 1},
            data={"task": "tutorial", "step": "tut_1002_set_owner_topic", "task_i": 0, "step_i": 1, "label": "入岛指引 · 2/6 定下称呼", "resumed": False}),
        _ev("sess-p1-a", 12, "setting_card", old + timedelta(seconds=70), player="player-alpha-0001", eff=67.0,
            data={"field_key": "NameForPlayer", "via_free_card": True, "action": "unlocked"}),
        _ev("sess-p1-a", 13, "step_done", old + timedelta(seconds=71), player="player-alpha-0001", eff=68.0,
            data={"task": "tutorial", "step": "tut_1002_set_owner_topic", "task_i": 0, "step_i": 1, "eff": 21.0, "resumed": False}),
        _ev("sess-p1-a", 14, "chain_done", old + timedelta(seconds=90), player="player-alpha-0001", eff=87.0,
            data={"task": "tutorial", "eff_s": 87.0}),
        _ev("sess-p1-a", 15, "pack_open", old + timedelta(seconds=100), player="player-alpha-0001", eff=97.0,
            data={"pack_id": "pack_island", "rarity": "Epic", "is_new": True, "item_id": 10021}),
        _ev("sess-p1-a", 16, "synthesis", old + timedelta(seconds=110), player="player-alpha-0001", eff=107.0,
            data={"to_rarity": "Rare", "is_new": True, "item_id": 10055}),
        _ev("sess-p1-a", 17, "shop_buy", old + timedelta(seconds=120), player="player-alpha-0001", eff=117.0,
            data={"item_id": 10088, "rarity": "Common", "price": 120}),
        _ev("sess-p1-a", 18, "imagination", old + timedelta(seconds=130), player="player-alpha-0001", eff=127.0,
            data={"img_type": "Food", "action": "triggered", "img_id": 30001}),
        _ev("sess-p1-a", 19, "imagination", old + timedelta(seconds=145), player="player-alpha-0001", eff=142.0,
            data={"img_type": "Food", "action": "completed", "img_id": 30001}),
        _ev("sess-p1-a", 20, "pair_interact", old + timedelta(seconds=160), player="player-alpha-0001", eff=157.0,
            data={"interact_id": "hello", "action": "start"}),
        _ev("sess-p1-a", 21, "pair_interact", old + timedelta(seconds=175), player="player-alpha-0001", eff=172.0,
            data={"action": "relation_new"}),
        _ev("sess-p1-a", 22, "movie_play", old + timedelta(seconds=180), player="player-alpha-0001", eff=177.0,
            data={"movie_id": "movie_daily_fortune", "action": "start"}),
        _ev("sess-p1-a", 23, "movie_play", old + timedelta(seconds=210), player="player-alpha-0001", eff=207.0,
            data={"movie_id": "movie_daily_fortune", "action": "finish"}),
        _ev("sess-p1-a", 24, "cat_action", old + timedelta(seconds=220), player="player-alpha-0001", eff=217.0,
            data={"action": "create", "total_cats": 2}),
        _ev("sess-p1-a", 25, "pomodoro", old + timedelta(seconds=230), player="player-alpha-0001", eff=227.0,
            data={"action": "start", "minutes": 25}),
        _ev("sess-p1-a", 26, "pomodoro", old + timedelta(seconds=260), player="player-alpha-0001", eff=257.0,
            data={"action": "claim", "reward_gold": 120, "reward_exp": 30}),
        _ev("sess-p1-a", 27, "audio_change", old + timedelta(seconds=265), player="player-alpha-0001", eff=262.0,
            data={"bgm_track": "moonlit", "bgm_enabled": True, "waves": True, "rain": False, "birdsong": True}),
        _ev("sess-p1-a", 28, "net_room", old + timedelta(seconds=270), player="player-alpha-0001", eff=267.0,
            data={"action": "enter", "is_host": True, "member_count": 2}),
        _ev("sess-p1-a", 29, "net_room", old + timedelta(seconds=280), player="player-alpha-0001", eff=277.0,
            data={"action": "gift_helped", "pack_id": "pack_meowdew"}),
        _ev("sess-p1-a", 30, "pet_mode", old + timedelta(seconds=285), player="player-alpha-0001", eff=282.0,
            data={"mode": "sit_together", "enabled": True}),
        _ev("sess-p1-a", 31, "refused", old + timedelta(seconds=290), player="player-alpha-0001", eff=287.0,
            data={"reason": "gold_not_enough", "context": "toast"}),
        _ev("sess-p1-a", 32, "heartbeat", old + timedelta(seconds=320), player="player-alpha-0001", eff=317.0, fg=350.0, afk=33.0, bg=10.0,
            data={"inputs": 400, "win_kb": 260, "win_mouse": 100, "win_pen": 40, "state": "active", "fps": 60}),
        _ev("sess-p1-a", 33, "leave", old + timedelta(seconds=360), player="player-alpha-0001", eff=350.0, fg=390.0, afk=40.0, bg=20.0,
            data={"inputs": 450, "win_kb": 30, "win_mouse": 15, "win_pen": 5}),
    ]

    # 玩家 1 次日回访（满 24h 后再次启动）
    s1_return = [
        _ev("sess-p1-b", 1, "boot", recent, player="player-alpha-0001", session_n=2, data={"is_new_save": False, "os": "Windows", "screen_count": 2, "lang": "zh_CN"}),
        _ev("sess-p1-b", 2, "ready", recent + timedelta(seconds=2), player="player-alpha-0001", session_n=2, data={"load_ms": 2100}),
        _ev("sess-p1-b", 3, "panel", recent + timedelta(seconds=10), player="player-alpha-0001", session_n=2, eff=8.0, data={"action": "open", "name": "cat_house"}),
        _ev("sess-p1-b", 4, "panel", recent + timedelta(seconds=35), player="player-alpha-0001", session_n=2, eff=33.0, data={"action": "close", "name": "cat_house", "dwell_s": 25.0, "interacted": False}),
        _ev("sess-p1-b", 5, "leave", recent + timedelta(seconds=55), player="player-alpha-0001", session_n=2, eff=50.0, data={"inputs": 60, "win_kb": 40, "win_mouse": 20, "win_pen": 0}),
    ]

    # 玩家 2：停在第 1 步跳过引导 + 触发 1 次技术报错，未回访
    s2 = [
        _ev("sess-p2-a", 1, "boot", old + timedelta(hours=1), player="player-beta-0002", data={"is_new_save": True, "os": "Windows", "screen_count": 1, "lang": "en_US"}),
        _ev("sess-p2-a", 2, "ready", old + timedelta(hours=1, seconds=4), player="player-beta-0002", data={"load_ms": 4200}),
        _ev("sess-p2-a", 3, "step_start", old + timedelta(hours=1, seconds=5), player="player-beta-0002", eff=1.0,
            where={"task": "tutorial", "step": "tut_1001_save_dressup", "room": "desktop", "day": 1},
            data={"task": "tutorial", "step": "tut_1001_save_dressup", "task_i": 0, "step_i": 0, "label": "入岛指引 · 1/6 初次试衣", "resumed": False}),
        _ev("sess-p2-a", 4, "tutorial_skip", old + timedelta(hours=1, seconds=18), player="player-beta-0002", eff=14.0,
            where={"task": "tutorial", "step": "tut_1001_save_dressup", "room": "desktop", "day": 1},
            data={"at_step": 1001}),
        _ev("sess-p2-a", 5, "error", old + timedelta(hours=1, seconds=22), player="player-beta-0002", eff=18.0,
            data={"kind": "network", "at": "playergen", "message": "timeout"}),
        _ev("sess-p2-a", 6, "leave", old + timedelta(hours=1, seconds=25), player="player-beta-0002", eff=20.0,
            data={"inputs": 15, "win_kb": 10, "win_mouse": 5, "win_pen": 0}),
    ]

    # 内部调试流量（默认外部口径必须排除）
    s_internal = [
        _ev("sess-dev-1", 1, "boot", recent, player="dev-tester", tb="md-dev", internal=True, data={"is_new_save": True, "os": "Windows", "screen_count": 1, "lang": "zh_CN"}),
        _ev("sess-dev-1", 2, "ready", recent + timedelta(seconds=1), player="dev-tester", tb="md-dev", internal=True, data={"load_ms": 900}),
        _ev("sess-dev-1", 3, "panel", recent + timedelta(seconds=5), player="dev-tester", tb="md-dev", internal=True, eff=4.0, data={"action": "open", "name": "settings"}),
    ]

    for batch in (s1, s1_return, s2, s_internal):
        accept_lumina_batch(db_path, {"events": batch})


@pytest.fixture
def desktop_board(tmp_path, monkeypatch):
    """启动真实 developer_admin HTTP 服务（临时端口 + 独立 SQLite + 测试凭据）。"""
    creds = tmp_path / "bug_admin.json"
    creds.write_text(json.dumps({"username": "admin", "password": "secret-passphrase-123", "secret": "k" * 40}), encoding="utf-8")
    db_file = str(tmp_path / "conversations.db")
    _seed_sample_db(db_file)
    monkeypatch.setenv("BUG_ADMIN_CREDENTIALS", str(creds))
    monkeypatch.setenv("DB_PATH", db_file)

    handler_cls = _developer_admin.Handler if _developer_admin is not None else views._StandaloneHandler
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def request(path, body=None, cookie=None, content_type=None):
        conn = http.client.HTTPConnection(*server.server_address, timeout=10)
        headers = {"Cookie": cookie} if cookie else {}
        if content_type:
            headers["Content-Type"] = content_type
        conn.request("POST" if body is not None else "GET", path, body, headers)
        resp = conn.getresponse()
        payload = resp.read().decode("utf-8")
        res = (resp.status, dict(resp.getheaders()), payload)
        conn.close()
        return res

    yield request
    server.shutdown()
    worker.join()
    server.server_close()


def test_store_handles_empty_unmigrated_db_gracefully(tmp_path):
    """未建表的空 SQLite 不抛异常，稳定返回 schema_ready=False。"""
    empty_db = str(tmp_path / "empty.db")
    sqlite3.connect(empty_db).close()
    assert store.get_facets(empty_db)["schema_ready"] is False
    filters = store.parse_filters({"days": "14", "platform": "meowu_desktop", "audience": "external"})
    assert store.get_overview(filters, empty_db)["schema_ready"] is False
    assert store.get_features(filters, empty_db)["schema_ready"] is False
    assert store.get_players(filters, db_path=empty_db)["schema_ready"] is False
    assert store.get_session_detail("non-existent", db_path=empty_db) is None


def test_store_aggregates_all_desktop_metrics_accurately(tmp_path):
    """校验 KPI、24h 回访率、面板排行、6步引导漏斗、设备输入占比、玩法渗透与回放摘要精确无误。"""
    db_file = str(tmp_path / "metrics.db")
    _seed_sample_db(db_file)

    facets = store.get_facets(db_file)
    assert facets["schema_ready"] is True
    assert any(t["value"] == "md-friends-1" for t in facets["tbs"])
    assert any(p["value"] == "meowu_desktop" for p in facets["platforms"])

    # 外部测试玩家口径：仅包含 alpha 与 beta，排除 dev-tester
    ext = store.parse_filters({"days": "14", "platform": "meowu_desktop", "tb": "md-friends-1", "audience": "external"})
    ov = store.get_overview(ext, db_file)
    k = ov["kpis"]
    assert k["players"] == 2
    assert k["sessions"] == 3
    assert k["return_24h_num"] == 1 and k["return_24h_den"] == 2 and k["return_24h_pct"] == 50.0
    assert k["tutorial_done_players"] == 1
    assert k["refused_count"] == 1
    assert k["error_count"] == 1

    # 设备输入总计：kb=340, mouse=140, pen=45 -> total=525
    dev = ov["input_devices"]
    assert dev["keyboard"] == 340
    assert dev["mouse"] == 140
    assert dev["pen"] == 45
    assert dev["total"] == 525

    # 面板排行包含 wardrobe (38s, interacted=100%) 与 cat_house (25s, interacted=0%)
    panel_map = {p["name"]: p for p in ov["panels"]}
    assert panel_map["wardrobe"]["opens"] == 1
    assert panel_map["wardrobe"]["avg_dwell_s"] == 38.0
    assert panel_map["wardrobe"]["interacted_pct"] == 100.0
    assert panel_map["cat_house"]["opens"] == 1
    assert panel_map["cat_house"]["interacted_pct"] == 0.0

    # 6 步新手引导漏斗：step 1001 到达 2、完成 1、跳过 1
    funnel_map = {s["step_id"]: s for s in ov["tutorial_funnel"]["steps"]}
    assert funnel_map["1001"]["reached"] == 2
    assert funnel_map["1001"]["done"] == 1
    assert funnel_map["1001"]["skips"] == 1
    assert funnel_map["1002"]["reached"] == 1 and funnel_map["1002"]["done"] == 1

    # 核心玩法明细与受阻/错误榜
    ft = store.get_features(ext, db_file)
    assert ft["packs"]["total"] == 1 and ft["packs"]["new_pct"] == 100.0
    assert ft["economy"]["synthesis_total"] == 1 and ft["economy"]["shop_gold"] == 120
    assert ft["wardrobe"]["ai_submits"] == 1 and ft["wardrobe"]["ai_success_pct"] == 100.0
    assert ft["pomodoro"]["claims"] == 1 and ft["pomodoro"]["reward_gold"] == 120
    assert ft["net_room"]["enters"] == 1 and ft["net_room"]["gifts_helped"] == 1
    assert ft["audio"]["waves_pct"] == 100.0 and ft["audio"]["rain_pct"] == 0.0
    assert ft["refused_top"][0]["reason"] == "gold_not_enough"
    assert ft["errors_top"][0]["kind"] == "network"

    # 切换仅内部调试口径时只看到 dev-tester
    internal_f = store.parse_filters({"days": "14", "platform": "meowu_desktop", "audience": "internal"})
    ov_int = store.get_overview(internal_f, db_file)
    assert ov_int["kpis"]["players"] == 1
    assert ov_int["kpis"]["sessions"] == 1

    # 玩家目录搜索与单会话回放
    players = store.get_players(ext, search="alpha", sort="eff_desc", db_path=db_file)
    assert players["total"] == 1
    assert players["items"][0]["total_eff_s"] == 400.0

    detail = store.get_session_detail("sess-p1-a", db_path=db_file)
    assert detail is not None
    assert len(detail["events"]) == 33
    assert any("试衣间" in e["summary"] for e in detail["events"])
    assert any(e["is_pulse"] for e in detail["events"])


def test_http_auth_csp_endpoints_and_export(desktop_board):
    """验证 /desktop 登录鉴权、Cookie 作用域、CSP 头、所有 API 端点、路径穿越防护与 Markdown 导出。"""
    # 未登录：API 返 401，页面返登录表单
    st, _, _ = desktop_board("/desktop/api/overview")
    assert st == 401
    st, _, body = desktop_board("/desktop")
    assert st == 200 and "登录监控台" in body

    # 错误密码拒绝
    st, _, body = desktop_board(
        "/desktop/login",
        urlencode({"username": "admin", "password": "wrong-password"}),
        content_type="application/x-www-form-urlencoded",
    )
    assert st == 401 and "用户名或密码错误" in body

    # 正确密码登录并检查 Cookie 与跳转
    st, hdrs, _ = desktop_board(
        "/desktop/login",
        urlencode({"username": "admin", "password": "secret-passphrase-123"}),
        content_type="application/x-www-form-urlencoded",
    )
    assert st == 303 and hdrs.get("Location") == "/desktop"
    set_cookie = hdrs.get("Set-Cookie", "")
    assert "Path=/desktop" in set_cookie and "HttpOnly" in set_cookie and "SameSite=Strict" in set_cookie
    cookie = set_cookie.split(";")[0]

    # 主页面与严格 CSP
    st, hdrs, body = desktop_board("/desktop", cookie=cookie)
    assert st == 200 and "/desktop/static/app.js" in body
    assert "script-src 'self'" in hdrs.get("Content-Security-Policy", "")

    # 静态文件正常返回，路径穿越被拦截
    assert desktop_board("/desktop/static/app.css")[0] == 200
    assert desktop_board("/desktop/static/app.js")[0] == 200
    assert desktop_board("/desktop/static/../desktop_monitor_store.py", cookie=cookie)[0] == 404

    # 全部只读 JSON API 正常响应
    facets = json.loads(desktop_board("/desktop/api/facets", cookie=cookie)[2])
    assert facets["schema_ready"] is True
    ov = json.loads(desktop_board("/desktop/api/overview?days=14&platform=meowu_desktop&audience=external", cookie=cookie)[2])
    assert ov["kpis"]["players"] == 2
    ft = json.loads(desktop_board("/desktop/api/features?days=14&platform=meowu_desktop&audience=external", cookie=cookie)[2])
    assert ft["packs"]["total"] == 1
    pl = json.loads(desktop_board("/desktop/api/players?days=14&platform=meowu_desktop&audience=external", cookie=cookie)[2])
    assert pl["total"] == 2
    ss = json.loads(desktop_board("/desktop/api/sessions?days=14&platform=meowu_desktop&audience=external", cookie=cookie)[2])
    assert ss["total"] == 3
    detail = json.loads(desktop_board("/desktop/api/session/sess-p1-a", cookie=cookie)[2])
    assert detail["session"]["player_id"] == "player-alpha-0001"
    assert desktop_board("/desktop/api/session/not-exist", cookie=cookie)[0] == 404

    # 一键导出 Markdown 调优报告
    st, hdrs, md_text = desktop_board("/desktop/api/export.md?days=14&platform=meowu_desktop&audience=external", cookie=cookie)
    assert st == 200
    assert "attachment; filename=" in hdrs.get("Content-Disposition", "")
    assert "《喵呜桌面伙伴》行为监控调优报告" in md_text
    assert "试衣间" in md_text

    # 写方法拒绝（只读监控台）
    assert desktop_board("/desktop/api/overview", body="{}", cookie=cookie, content_type="application/json")[0] == 405


def test_deployment_wiring_for_caddy_docker_and_admin():
    """校验 developer_admin、Caddyfile 与 Dockerfile.metrics 均正确挂载 /desktop。"""
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    admin_src = (repo / "developer_admin.py").read_text(encoding="utf-8")
    caddy_src = (repo / "Caddyfile").read_text(encoding="utf-8")
    docker_src = (repo / "Dockerfile.metrics").read_text(encoding="utf-8")

    assert "import desktop_monitor_views" in admin_src
    assert "desktop_monitor_views.serve(self)" in admin_src
    assert 'desktop_monitor_views.serve(self, "POST")' in admin_src
    assert "/desktop /desktop/*" in caddy_src
    assert "desktop_monitor_store.py" in docker_src
    assert "desktop_monitor_views.py" in docker_src
    assert "COPY desktop_static /app/desktop_static" in docker_src
