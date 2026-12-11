"""Little-theater review board: which logged calls count, what they cost, labels surviving re-ingest, the HTTP boundary."""
import http.client
import json
import os
import threading
from contextlib import closing
from http.server import HTTPServer
from urllib.parse import urlencode

import pytest

import developer_admin
import theater_store

LIVE_PROMPT = ("你是喵呜岛「小剧场」的编剧。\n# 故事骨架：W4 嘴硬的在意\n# 角色\n## A：豆包（猫，在这一场演「嘴硬猫」）\n"
               "## B：摩卡（猫）\n")


def write_call(root, user, name, body, response=None, status=200, headers=None, stamp="2026-12-01T10:01:18.000001"):
    folder = root / user
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "request", "timestamp": stamp, "user_id": user, "headers": headers or {}, "body": body}]
    if response is not None:
        lines.append({"type": "response", "timestamp": stamp, "status_code": status, "duration_ms": 2750.5, "body": response})
    (folder / name).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")


def tool_answer(args, usage=(10000, 1000)):
    return {"model": "gemini-3.5-flash-lite", "choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
        {"function": {"name": "submit", "arguments": json.dumps(args, ensure_ascii=False)}}]}}],
            "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}}


def test_classify_reads_unity_versions_and_prompt_openings():
    assert theater_store.classify({"prompt_cache_key": "pawfishing-catagent:lumina-live:1f1c6fd9cedbaa:zh-CN"}) == ("live", "1f1c6fd9cedb")
    assert theater_store.classify({"prompt_cache_key": "pawfishing-catagent:lumina-recap:c3acbb8b2417ff"})[0] == "recap"
    assert theater_store.classify({"prompt_cache_key": "meowu-island-theater:v1:guess"}) == ("guess", "v1")
    director = {"messages": [{"role": "user", "content": "你是喵呜岛「小剧场」的演出导演。下面这场戏"}]}
    assert theater_store.classify(director) == ("director", "")
    assert theater_store.classify({"prompt_cache_key": "pawfishing:island-diary-v2:zh-CN", "messages": [
        {"role": "system", "content": "你是岛屿记录员。"}]}) is None
    impression = {"prompt_cache_key": "pawfishing-catagent:pair-impression-v1:zh-CN:pair-impression-v1", "messages": [
        {"role": "system", "content": "你为喵呜岛的两只猫分别整理对对方的长期印象。历史里“参与了一场小剧场”不算证据。"},
        {"role": "user", "content": '{"a":"鱼丸","b":"小福","history":[]}'}]}
    assert theater_store.classify(impression) == ("impression", "v1")
    assert theater_store.title_of("impression", theater_store.prompt_text(impression)) == "鱼丸 × 小福"
    # a named feature that only mentions the theater is not one of its calls
    assert theater_store.classify({"prompt_cache_key": "pawfishing-catagent:episode-tools-v13", "messages": [
        {"role": "system", "content": "你是喵呜岛「小剧场」的编剧"}]}) is None


def test_cost_uses_unity_rates_and_unknown_models_have_none():
    # (9000 uncached × 0.30 + 1000 cached × 0.03 + 500 × 2.50) / 1e6 USD × 7.25
    assert theater_store.cost_cny("gemini-3.5-flash-lite", 10000, 1000, 500) == round((2700 + 30 + 1250) / 1e6 * 7.25, 6)
    assert theater_store.cost_cny("gemini-3.8-flash", 10000, 0, 500) is None


def test_ingest_keeps_theater_calls_and_labels_survive(tmp_path):
    out = tmp_path / "output"
    headers = {"x-client-version": "unity-wegame-3.1.27", "x-client-platform": "windows", "x-is-development-build": "false"}
    live = {"prompt_cache_key": "pawfishing-catagent:lumina-live:1f1c6fd9cedb", "model": "gemini-3.5-flash-lite",
            "messages": [{"role": "user", "content": LIVE_PROMPT}]}
    write_call(out, "u-1", "20261201_100118_000-a.jsonl", live,
               tool_answer({"banner": "嘴硬到底", "lines": [{"who": "A", "say": "我才不在乎呢。"}]}), headers=headers)
    write_call(out, "u-1", "20261201_100200_000-b.jsonl", {"prompt_cache_key": "pawfishing:island-diary-v2",
                                                            "messages": [{"role": "user", "content": "你是岛屿记录员"}]}, {})
    write_call(out, "u-2", "20261201_100300_000-c.jsonl", live, {"error": "boom"}, status=500)
    with closing(theater_store.connect(str(tmp_path / "t.db"))) as db:
        assert theater_store.ingest(db, out) == 2
        assert theater_store.ingest(db, out) == 0
        items = theater_store.list_calls(db, {})["items"]
        good = next(i for i in items if i["user_id"] == "u-1")
        assert good["title"] == "嘴硬的在意 · 豆包 × 摩卡" and good["snippet"] == "嘴硬到底"
        assert good["client"] == "unity-wegame-3.1.27" and good["dev"] == 0 and good["version"] == "1f1c6fd9cedb"
        assert good["at"] == "2026-12-01T10:01:18+00:00"
        bad = next(i for i in items if i["user_id"] == "u-2")
        assert bad["error"].startswith("HTTP 500")
        assert theater_store.list_calls(db, {"error": "1"})["total"] == 1
        assert theater_store.list_calls(db, {"date": "2026-12-01"})["total"] == 2  # 18:01 Beijing

        theater_store.save_label(db, good["id"], "jesse", "bad", ["人设跑偏"], "嘴不够硬")
        theater_store.save_label(db, good["id"], "jesse", tags=["台词生硬"], note="第一句太平", line=0)
        (out / "u-1" / "20261201_100118_000-a.jsonl").write_text(
            (out / "u-1" / "20261201_100118_000-a.jsonl").read_text(encoding="utf-8") + "\n", encoding="utf-8")
        assert theater_store.ingest(db, out) == 1  # the file grew: re-read, labels kept
        call = theater_store.get_call(db, good["id"])
        assert call["label"]["verdict"] == "bad" and call["label"]["tags"] == ["人设跑偏"]
        assert call["line_labels"][0]["note"] == "第一句太平"
        assert call["roles"] == {"A": "豆包", "B": "摩卡"} and call["lines"][0]["text"] == "我才不在乎呢。"
        assert theater_store.list_calls(db, {"verdict": "bad"})["total"] == 1
        assert theater_store.list_calls(db, {"verdict": "todo"})["total"] == 1
        row = theater_store.stats(db, 36500)["versions"][0]
        assert row["n"] == 2 and row["bad"] == 1 and row["failed"] == 1 and list(map(list, row["tags"])) == [["人设跑偏", 1]]


def test_classifier_change_rereads_and_drops_non_theater(tmp_path, monkeypatch):
    out = tmp_path / "output"
    body = {"prompt_cache_key": "lumina-live:1f1c6fd9cedb", "messages": [{"role": "user", "content": LIVE_PROMPT}]}
    write_call(out, "u-1", "a.jsonl", body, tool_answer({"lines": []}))
    with closing(theater_store.connect(str(tmp_path / "t.db"))) as db:
        assert theater_store.ingest(db, out) == 1
        monkeypatch.setattr(theater_store, "classify", lambda b: None)
        assert theater_store.ingest(db, out) == 0 and theater_store.list_calls(db, {})["total"] == 1  # same version: skipped
        monkeypatch.setattr(theater_store, "CLASSIFIER", theater_store.CLASSIFIER + 1)
        theater_store.ingest(db, out)
        assert theater_store.list_calls(db, {})["total"] == 0


def test_unanswered_call_waits_then_counts(tmp_path):
    out = tmp_path / "output"
    write_call(out, "u-1", "x.jsonl", {"prompt_cache_key": "lumina-recap:c3acbb8b2417", "messages": []})
    path = out / "u-1" / "x.jsonl"
    with closing(theater_store.connect(str(tmp_path / "t.db"))) as db:
        assert theater_store.ingest(db, out, now=os.stat(path).st_mtime + 5) == 0
        assert theater_store.ingest(db, out, now=os.stat(path).st_mtime + 3600) == 1
        assert theater_store.list_calls(db, {})["items"][0]["error"] == "没有收到响应"


@pytest.fixture
def board(tmp_path, monkeypatch):
    config = tmp_path / "credentials.json"
    config.write_text(json.dumps({"username": "tester", "password": "test-board-passphrase", "secret": "s" * 32}))
    monkeypatch.setenv("BUG_ADMIN_CREDENTIALS", str(config))
    monkeypatch.setenv("THEATER_DB", str(tmp_path / "t.db"))
    out = tmp_path / "output"
    write_call(out, "u-1", "a.jsonl", {"prompt_cache_key": "lumina-live:1f1c6fd9cedb", "messages": [
        {"role": "user", "content": LIVE_PROMPT}]}, tool_answer({"lines": [{"who": "A", "say": "哼"}]}))
    with closing(theater_store.connect()) as db:
        theater_store.ingest(db, out)
    server = HTTPServer(("127.0.0.1", 0), developer_admin.Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def request(path, body=None, cookie=None, content_type=None):
        connection = http.client.HTTPConnection(*server.server_address)
        headers = {"Cookie": cookie} if cookie else {}
        if content_type:
            headers["Content-Type"] = content_type
        connection.request("POST" if body is not None else "GET", path, body, headers)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read().decode()
        connection.close()
        return result

    yield request
    server.shutdown()
    worker.join()
    server.server_close()


def test_board_requires_login_and_saves_labels(board):
    status, _, body = board("/theater/api/list")
    assert status == 401
    status, _, body = board("/theater")
    assert "登录" in body
    status, headers, _ = board("/theater/login", urlencode({"username": "tester", "password": "wrong"}),
                               content_type="application/x-www-form-urlencoded")
    assert status == 401
    status, headers, _ = board("/theater/login", urlencode({"username": "tester", "password": "test-board-passphrase"}),
                               content_type="application/x-www-form-urlencoded")
    assert status == 303 and "Path=/theater" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]
    status, headers, body = board("/theater", cookie=cookie)
    assert status == 200 and "/theater/static/app.js" in body and "script-src 'self'" in headers["Content-Security-Policy"]
    items = json.loads(board("/theater/api/list", cookie=cookie)[2])["items"]
    ident = items[0]["id"]
    status, _, body = board(f"/theater/api/label/{ident}", json.dumps({"verdict": "good", "tags": ["重复"]}), cookie,
                            "application/json")
    assert status == 200 and json.loads(body)["label"]["by"] == "tester"
    assert board(f"/theater/api/label/{ident}", "verdict=good", cookie, "application/x-www-form-urlencoded")[0] == 400
    assert board("/theater/api/call/0000000000000000", cookie=cookie)[0] == 404
    assert board("/theater/static/../theater_store.py", cookie=cookie)[0] == 404


def test_rsi_flags_and_hotfix_manifest(tmp_path, monkeypatch, board):
    """验证语义版本号识别、小剧场硬伤自动标记、黄金集星标筛选，以及免登录热更灰度分发接口。"""
    import gzip
    import theater_prompts

    # 1. 验证新语义版本格式识别与小剧场硬伤自动检测（撞名、漏必用词、括号动作、说话打瞌睡、漏句末标点）
    ver_kind = theater_store.classify({"prompt_cache_key": "lumina-live:v13-5d02a1c8"})
    assert ver_kind == ("live", "v13-5d02a1c8")

    collision_prompt = (
        "# 故事骨架：21 抢功与甩锅\n\n"
        "## A：小黑（猫，抢功猫）\n## B：浪花（猫，抢功猫）\n\n"
        "# 必须用上的素材\n- 夸的东西（物）：「鱼汤」\n- 不在场的那位（角色）：「小黑」\n\n"
        "# 这一场的话题\n「鱼汤」是玩家选的话题。"
    )
    out = tmp_path / "out_rsi"
    write_call(out, "u-rsi", "bad.jsonl",
               {"prompt_cache_key": "lumina-live:v2-abcd1234", "messages": [{"role": "user", "content": collision_prompt}]},
               tool_answer({"lines": [{"who": "A", "say": "（小声）味道真不错呀", "do": "doze"},
                                      {"who": "B", "say": "怪小黑吧！", "do": "talk"}]}))
    with closing(theater_store.connect(str(tmp_path / "rsi.db"))) as db:
        assert theater_store.ingest(db, out) == 1
        items = theater_store.list_calls(db, {"version": "v2-abcd1234"})["items"]
        assert len(items) == 1
        flags = items[0]["flags"]
        for expected in ("missing_word", "actor_collision", "sleep_talk", "missing_punct", "bracket"):
            assert expected in flags
        # 测试 starred 保存与按 verdict=starred 筛选
        cid = items[0]["id"]
        saved = theater_store.save_label(db, cid, "tester", verdict="bad", tags=["逻辑不通"], note="撞名了", starred=True)
        assert saved["label"]["starred"] is True
        assert theater_store.list_calls(db, {"verdict": "starred"})["total"] == 1

    # 2. 验证公开热更接口 /theater/prompts/manifest（免 Cookie 登录 + 按 uid 稳定灰度 + 防路径穿越）
    pdir = tmp_path / "prompts"
    pdir.mkdir()
    monkeypatch.setenv("THEATER_PROMPT_DIR", str(pdir))
    gz_payload = gzip.compress(b'{"sourceSha":"v2-abcd1234"}')
    (pdir / "live-v1-11112222.json.gz").write_bytes(gz_payload)
    (pdir / "live-v2-abcd1234.json.gz").write_bytes(gz_payload)
    (pdir / "manifest.json").write_text(json.dumps({
        "updatedAt": "2026-12-02T00:00:00Z",
        "contracts": {
            "1": {
                "live": {
                    "stable": {"version": "v1-11112222", "sha256": "s1", "gzBytes": len(gz_payload), "file": "live-v1-11112222.json.gz"},
                    "canary": {"version": "v2-abcd1234", "sha256": "s2", "gzBytes": len(gz_payload), "file": "live-v2-abcd1234.json.gz", "percent": 50},
                }
            }
        }
    }), encoding="utf-8")

    # 未登录直接请求 manifest 应返回 200，且 50% 灰度应能分流出 stable 与 canary 两种桶
    seen_channels = set()
    for i in range(30):
        st, _, raw = board(f"/theater/prompts/manifest?contract=1&uid=player-{i}")
        assert st == 200
        seen_channels.add(json.loads(raw)["bundles"]["live"]["channel"])
    assert seen_channels == {"stable", "canary"}

    # 下载合法热更包成功，非法文件名或目录穿越返回 404
    assert gzip.decompress(theater_prompts.read_bundle_bytes("live-v2-abcd1234.json.gz")) == b'{"sourceSha":"v2-abcd1234"}'
    (pdir / "recap-v1-00001111.json.gz").write_bytes(b"ascii-bytes-for-text-fixture")
    st_ok, hdrs, raw_dl = board("/theater/prompts/recap-v1-00001111.json.gz")
    assert st_ok == 200 and raw_dl == "ascii-bytes-for-text-fixture" and "immutable" in hdrs.get("Cache-Control", "")
    assert board("/theater/prompts/../manifest.json")[0] == 404
    assert board("/theater/prompts/evil.txt")[0] == 404
