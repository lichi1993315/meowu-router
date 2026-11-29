"""HTTP boundary tests for the private board and its Feishu deep links."""
import http.client
import json
import threading
from http.cookies import SimpleCookie
from http.server import HTTPServer
from unittest.mock import MagicMock
from urllib.parse import urlencode

import pytest

import bug_views
import developer_admin


@pytest.fixture
def board(tmp_path, monkeypatch):
    config = tmp_path / "credentials.json"
    config.write_text(json.dumps({"username": "tester", "password": "test-board-passphrase", "secret": "s" * 32}))
    monkeypatch.setenv("BUG_ADMIN_CREDENTIALS", str(config))
    server = HTTPServer(("127.0.0.1", 0), developer_admin.Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def request(path, form=None, cookie=None):
        connection = http.client.HTTPConnection(*server.server_address)
        headers = {"Cookie": cookie} if cookie else {}
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        connection.request("POST" if form is not None else "GET", path,
                           urlencode(form) if form is not None else None, headers)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read().decode()
        connection.close()
        return result

    yield request
    server.shutdown()
    worker.join()
    server.server_close()


def login(board):
    status, headers, _ = board("/bugs/login", {"username":"tester", "password":"test-board-passphrase",
                                               "next":"/bugs/BUG-000001"})
    assert (status, headers["Location"]) == (303, "/bugs/BUG-000001")
    jar = SimpleCookie(headers["Set-Cookie"])
    morsel = jar[bug_views.COOKIE]
    assert morsel["httponly"] and morsel["secure"] and morsel["path"] == "/bugs"
    return f"{morsel.key}={morsel.value}", bug_views.signature(b"s" * 32, "form:" + morsel.value)


def test_private_deep_link_and_open_redirect(board, monkeypatch):
    for path in ["/bugs", "/bugs/BUG-000001", "/bugs?player=test"]:
        status, headers, _ = board(path, cookie=developer_admin.AUTH_COOKIE_NAME+"="+
                                  developer_admin.build_auth_cookie(developer_admin.ADMIN_USERNAME))
        assert status == 303 and headers["Location"] == "/bugs/login?" + urlencode({"next":path})
    status, headers, body = board("/bugs/login", {"username":"tester","password":"invalid"})
    assert status == 401 and "<script>" not in body and "script-src" not in headers["Content-Security-Policy"]
    cookie, _ = login(board)
    for value in ["https://other.example", "//other.example", "/bugs/../raw", "/bugs%0d%0aLocation:", "/bugs/BUG-1#fragment"]:
        _, headers, _ = board("/bugs/login?" + urlencode({"next":value}), cookie=cookie)
        assert headers["Location"] == "/bugs"
    monkeypatch.setenv("BUG_ADMIN_CREDENTIALS", "/nonexistent/board-example.json")
    assert board("/bugs", cookie=cookie)[0] == 503


def test_edit_posts_have_csrf_and_revision(board, monkeypatch):
    cookie, csrf = login(board)
    db = MagicMock()
    monkeypatch.setattr(bug_views.bug_store, "connect", lambda: db)
    update = MagicMock()
    monkeypatch.setattr(bug_views.bug_store, "update_bug", update)
    data = {"action":"transition","status":"待验收","revision":"3","reason":"核对公开包"}
    status, _, _ = board("/bugs/BUG-000001", data, cookie)
    assert status == 403
    update.assert_not_called()
    status, headers, _ = board("/bugs/BUG-000001", dict(data, csrf=csrf), cookie)
    assert (status,headers["Location"]) == (303, "/bugs/BUG-000001")
    update.assert_called_once_with(db, "BUG-000001", "transition", "tester", status="待验收", revision=3, reason="核对公开包")


def test_private_index_filters_and_output_encoding(board, monkeypatch):
    cookie, _ = login(board)
    db = MagicMock()
    monkeypatch.setattr(bug_views.bug_store, "connect", lambda: db)
    monkeypatch.setattr(bug_views.bug_store, "health", lambda _: {"releases":[],"ingest":{}})
    monkeypatch.setattr(bug_views.bug_feishu, "status", lambda _: {})
    listing = MagicMock(return_value=[])
    monkeypatch.setattr(bug_views.bug_store, "list_bugs", listing)
    hostile = '<script>alert(1)</script>'
    status, headers, body = board("/bugs?" + urlencode({"q":hostile, "player":"p", "scope":"all"}), cookie=cookie)
    assert status == 200 and hostile not in body and "&lt;script&gt;" in body
    listing.assert_called_once_with(db, latest=False, player="p", q=hostile)
    assert headers["Cache-Control"] == "no-store" and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert f"script-src 'sha256-{bug_views.INDEX_SCRIPT_HASH}'" in headers["Content-Security-Policy"]
    assert "connect-src 'self'" in headers["Content-Security-Policy"]
    assert "每 60 秒自动刷新" in body


def test_workflow_writes_visible_in_detail_and_list(board, tmp_path, monkeypatch):
    from contextlib import closing
    from bug_store import add_sample, connect, get_bug
    monkeypatch.setenv("BUG_DB_PATH", str(tmp_path / "test.sqlite"))
    with closing(connect()) as db, db:
        add_sample(db, dict(key="r1", fingerprint="s1", title="缺少配置", module="测试", priority="P2",
                            classification_reason="可定位", source="diagnostic", player="test-player",
                            session="x", channel="taptap", version="unity-test",
                            occurred="2026-01-01T23:54:01.123456+00:00", received="2026-01-02T00:01:00+00:00",
                            message="<缺少配置>", stack="Acme.Example()", context={"scene":"World"}))
    cookie, csrf = login(board)
    entry = "/bugs/BUG-000001"
    for target, fields in [("待修复", {"reason":"正常入口可复现"}), ("修复中", {"owner":"tester"}),
                           ("待验收", {"branch":"fix/example", "commit_sha":"a" * 40, "evidence":"回归测试通过"}),
                           ("已修复", {"evidence":"正式入口回测通过"})]:
        with closing(connect()) as db:
            row = get_bug(db, "BUG-000001")
        status, headers, _ = board(entry, {"action":"transition", "status":target,"csrf":csrf,
                                           "revision":row["revision"], **fields},cookie)
        assert (status, headers.get("Location")) == (303, entry)
    status, headers, body = board(entry, cookie=cookie)
    assert status == 200 and "已修复" in body and "正式入口回测通过" in body
    assert "<script>" not in body and "script-src" not in headers["Content-Security-Policy"]
    assert body.count("2026-01-02 07:54:01") == 2
    assert "&lt;缺少配置&gt;" in body and "test-player" in body
    stale = {"action":"edit", "priority":"P1", "csrf":csrf, "revision":row["revision"]}
    status, _, body = board(entry, stale,cookie)
    assert status == 400 and "记录已更新" in body
    status, _, body = board("/bugs?" + urlencode({"scope":"all", "status":"已修复"}),cookie=cookie)
    assert status == 200 and "BUG-000001" in body
    assert body.count("2026-01-02 07:54:01") == 4
    assert "首次发生（北京时间）" in body and "最近发生（北京时间）" in body
