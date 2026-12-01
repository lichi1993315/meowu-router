"""Cost ledger: every logged call gets a priced row, the backfill fills the gaps, catgen orders land, anomalies fire once."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest

import llm_ledger
from tests.test_theater_monitor import tool_answer, write_call

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp()  # 20:00 Beijing


@pytest.fixture()
def db(tmp_path):
    with closing(llm_ledger.connect(str(tmp_path / "ledger.sqlite3"))) as conn:
        yield conn


def diary(n):
    return {"model": "gemini-3.5-flash-lite", "prompt_cache_key": "pawfishing:island-diary-v2:zh-CN:outline",
            "tool_choice": {"type": "function", "function": {"name": "submit_island_diary_outline"}},
            "messages": [{"role": "user", "content": "outline %d" % n}]}


def test_every_call_is_priced_and_named(db, tmp_path):
    out = tmp_path / "output"
    write_call(out, "u1", "a.jsonl", diary(1), tool_answer({"events": []}, usage=(10000, 200)),
               headers={"x-client-version": "unity-wegame-3.1.27", "x-client-platform": "windows"})
    episode = {"prompt_cache_key": "pawfishing-catagent:episode-tools-v3", "messages": []}
    write_call(out, "u1", "b.jsonl", episode, tool_answer({}, usage=(3000, 100)))
    write_call(out, "u2", "c.jsonl", {"prompt_cache_key": "x"}, {"error": "busy"}, status=429)
    assert llm_ledger.ingest_logs(db, out, now=NOW) == 3
    rows = {r["ref"]: dict(r) for r in db.execute("SELECT * FROM ledger")}
    a = rows["u1/a.jsonl"]
    assert (a["kind"], a["tool"], a["model"], a["status"]) == ("diary", "submit_island_diary_outline", "gemini-3.5-flash-lite", "ok")
    assert a["cost_cny"] == pytest.approx((10000 * 0.30 + 200 * 2.50) / 1e6 * 7.25)
    assert a["day"] == "2026-12-01" and a["dev"] == 0
    assert rows["u1/b.jsonl"]["kind"] == "episode"  # background calls are not sampled in the ledger
    failed = rows["u2/c.jsonl"]
    assert failed["status"] == "error" and failed["error"].startswith("HTTP 429") and failed["cost_cny"] is None
    assert llm_ledger.ingest_logs(db, out, now=NOW) == 0  # read once


def test_backfill_takes_only_what_the_logs_no_longer_cover(db, tmp_path):
    out = tmp_path / "output"
    write_call(out, "u1", "live.jsonl", diary(1), tool_answer({}, usage=(100, 10)))
    llm_ledger.ingest_logs(db, out, now=NOW)
    conv = tmp_path / "conversations.db"
    with closing(sqlite3.connect(conv)) as c:
        c.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY, timestamp TEXT, user_id TEXT, user_query TEXT,"
                  " ai_action TEXT, duration_ms REAL, prompt_tokens INT, completion_tokens INT, cached_tokens INT,"
                  " file_path TEXT, message_type TEXT, client_version TEXT, client_platform TEXT, is_development_build INT)")
        c.executemany("INSERT INTO conversations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (1, "2026-11-28T03:00:00", "u1", "", "save_daily_episode", 1600, 2700, 300, 0, "/app/output/u1/old.jsonl", "chat", "", "", 0),
            (2, "2026-11-28T03:01:00", "u1", "你好", "", 700, 2900, 20, 0, "/app/output/u1/old2.jsonl", "chat", "", "", 0),
            (3, "2026-11-28T03:02:00", "u1", "", "perform", 800, 5000, 20, 0, "/app/output/u1/old3.jsonl", "chat", "", "", 0),
            (4, "2026-12-01T10:01:18", "u1", "", "submit_island_diary_outline", 1, 100, 10, 0, "/app/output/u1/live.jsonl", "chat", "", "", 0),
            (5, "2026-11-28T03:03:00", "u1", "[LOGIN]", "login", 0, 0, 0, 0, "/app/output/u1/s.jsonl#login", "login", "", "", 0),
        ])
        c.commit()
    assert llm_ledger.backfill_conversations(db, str(conv), now=NOW) == 3
    kinds = {r["ref"]: (r["kind"], r["assumed_model"]) for r in db.execute("SELECT * FROM ledger")}
    assert kinds["conversations:1"] == ("episode", 1)
    assert kinds["conversations:2"] == ("cat_reply", 1)
    assert kinds["conversations:3"] == ("cat_auto", 1)
    assert llm_ledger.kind_of_action("", False) == "cat_reply" and llm_ledger.kind_of_action("station_chat", True) == "station"
    assert kinds["u1/live.jsonl"] == ("diary", 0)  # the raw log wins; the backfill does not overwrite it


def test_catgen_orders_land_once_per_file_change(db, tmp_path):
    file = tmp_path / "catgen.jsonl"
    order = {"id": "j1", "type": "player", "code": "PR151", "state": "done", "created": 1796134809791,
             "ended": 1796135254932, "model": "gpt-6.2-sol", "tokens": {"input": 2215456, "cached": 2127360, "output": 2830},
             "credits": 52, "total_cny": 17.07, "player_id": "p1", "client": "unity", "client_version": "wegame-3.1.27"}
    file.write_text(json.dumps(order) + "\n", encoding="utf-8")
    assert llm_ledger.ingest_catgen(db, file) == 1
    assert llm_ledger.ingest_catgen(db, file) == 0
    row = dict(db.execute("SELECT * FROM ledger").fetchone())
    assert (row["kind"], row["provider"], row["cost_cny"], row["credits"], row["user_id"]) == ("catgen_player", "codex", 17.07, 52, "p1")


def test_overview_kinds_players_and_loop_alert(db, tmp_path):
    out = tmp_path / "output"
    for i in range(70):  # the island-diary loop: one player, one kind, one hour
        write_call(out, "loop", f"d{i}.jsonl", diary(i), tool_answer({}, usage=(10500, 300)), stamp=f"2026-12-01T09:{i % 60:02d}:00")
    write_call(out, "calm", "x.jsonl", {"prompt_cache_key": "pawfishing-catagent:no-tools-v3", "messages": []},
               {"model": "gemini-3.5-flash-lite", "choices": [{"message": {"content": "喵"}}],
                "usage": {"prompt_tokens": 2900, "completion_tokens": 10}}, stamp="2026-12-01T09:30:00")
    llm_ledger.ingest_logs(db, out, now=NOW)
    s = llm_ledger.summary(db, 7, now=NOW)
    assert s["kpi"]["today"]["n"] == 71 and s["daily"][-1]["groups"]["diary"] > 0
    k = llm_ledger.kinds(db, "2026-12-01", "2026-12-01")
    assert k["kinds"][0]["kind"] == "diary" and k["kinds"][0]["share"] > .9
    p = llm_ledger.players(db, "2026-12-01")
    assert p["players"][0]["user_id"] == "loop" and p["players"][0]["top"][0]["kind"] == "diary"
    sent = []
    assert llm_ledger.alert_new(db, now=NOW, send=lambda t: sent.append(t) or True) >= 1
    assert "循环空转" in sent[0]
    assert llm_ledger.alert_new(db, now=NOW, send=lambda t: sent.append(t) or True) == 0  # once only


def test_daily_report_goes_out_once_after_nine(db, tmp_path):
    out = tmp_path / "output"
    write_call(out, "u", "a.jsonl", diary(1), tool_answer({}, usage=(1000, 10)), stamp="2026-11-30T05:00:00")
    llm_ledger.ingest_logs(db, out, now=NOW)
    sent = []
    eight = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp()  # 08:00 Beijing
    assert not llm_ledger.maybe_daily_report(db, now=eight, send=lambda t: sent.append(t) or True)
    assert llm_ledger.maybe_daily_report(db, now=NOW, send=lambda t: sent.append(t) or True)
    assert not llm_ledger.maybe_daily_report(db, now=NOW, send=lambda t: sent.append(t) or True)
    assert "2026-11-30" in sent[0] and "岛屿日记" in sent[0]


def test_unpriced_model_is_flagged_not_zeroed(db, tmp_path):
    out = tmp_path / "output"
    write_call(out, "u", "a.jsonl", {"prompt_cache_key": "x", "model": "gemini-9"},
               {"model": "gemini-9", "choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 1}})
    llm_ledger.ingest_logs(db, out, now=NOW)
    assert db.execute("SELECT cost_cny FROM ledger").fetchone()[0] is None
    assert any(a["rule"] == "unpriced" for a in llm_ledger.anomalies(db, "2026-12-01"))


def test_catgen_sync_keeps_private_fields_home(tmp_path):
    from deploy.nas import catgen_cost_sync as sync
    job = {"id": "j", "state": "done", "created": 1, "ended": 2, "address": "1.2.3.4",
           "source": {"playerId": "p", "playerName": "KK", "accountKey": "device:p", "client": "unity", "version": "wegame-3.1.27"},
           "metrics": {"model": "gpt-6.2-sol", "tokens": {"input": 10, "cachedInput": 5, "output": 1},
                       "credits": {"net": 6}, "estimatedCost": {"totalCny": 1.5}}}
    order = sync.order_of(job, "player")
    text = json.dumps(order, ensure_ascii=False)
    assert order["total_cny"] == 1.5 and order["dev"] is False
    assert "1.2.3.4" not in text and "KK" not in text and "device:" not in text
    assert sync.order_of({**job, "dryRun": True}, "player") is None
    assert sync.order_of({**job, "source": {"version": "preview-test"}}, "player")["dev"] is True
