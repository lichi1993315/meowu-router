"""Player-made characters on the review board: the NAS list (deploy/nas/catgen_chars_sync.py) and matching a chat's
resident to the character that drew it (catgen_chars.py)."""
import importlib.util
import json
from contextlib import closing
from pathlib import Path

import catgen_chars
import theater_store

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("catgen_chars_sync", ROOT / "deploy/nas/catgen_chars_sync.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


def rec(id_, user, name, created, state="done", thumb=True):
    return {"id": id_, "code": "PR" + id_, "user_id": user, "name": name, "state": state, "created": created,
            "thumb": f"{id_}-r.webp" if thumb and state == "done" else ""}


def test_sync_keeps_real_player_orders_and_no_personal_fields():
    job = {"id": "1-a", "state": "done", "name": " 果酱 ", "created": 1796000000000, "package": {"code": "PR9"},
           "preview": {"rev": "abc"}, "address": "::ffff:1.2.3.4", "photo": "photo.png",
           "source": {"client": "unity", "playerId": "u-1", "playerName": "晓月", "accountKey": "steam:1", "version": "wegame-3.1"}}
    r = sync.record_of(job)
    assert r["name"] == "果酱" and r["code"] == "PR9" and r["user_id"] == "u-1" and r["created"].startswith("2026")
    assert not {"address", "photo", "playerName", "accountKey"} & set(r) and "晓月" not in json.dumps(r, ensure_ascii=False)
    assert sync.record_of({**job, "dryRun": True}) is None
    assert sync.record_of({**job, "source": {}}) is None          # made before the game sent who asked
    assert sync.record_of({**job, "state": "running"}) is None


def test_sync_build_writes_index_and_thumbs(tmp_path):
    from PIL import Image
    job_dir = tmp_path / "data/players/jobs/1-a"
    job_dir.mkdir(parents=True)
    Image.new("RGBA", (600, 400), (200, 100, 50, 255)).save(job_dir / "preview.png")
    (job_dir / "job.json").write_text(json.dumps({"id": "1-a", "state": "done", "name": "果酱", "created": 1,
                                                  "preview": {"rev": "r1"}, "source": {"playerId": "u-1"}}))
    out = tmp_path / "out"
    (out / "thumbs").mkdir(parents=True)
    (out / "thumbs/gone-x.webp").write_bytes(b"old")
    records = sync.build(tmp_path / "data", out)
    assert [r["thumb"] for r in records] == ["1-a-r1.webp"]
    with Image.open(out / "thumbs/1-a-r1.webp") as im:
        assert max(im.size) == sync.THUMB
    assert not (out / "thumbs/gone-x.webp").exists()
    assert json.loads((out / "index.jsonl").read_text(encoding="utf-8"))["name"] == "果酱"


def test_resolve_tells_own_borrowed_cat_and_unknown():
    ix = catgen_chars.Index([
        rec("1", "u-1", "果酱", "2026-12-01T00:00:00+00:00"),
        rec("2", "u-1", "果酱", "2026-12-05T00:00:00+00:00"),
        rec("3", "u-1", "来财", "2026-12-02T00:00:00+00:00", state="failed"),
        rec("4", "u-2", "阿狸", "2026-12-01T00:00:00+00:00"),
        rec("5", "u-2", "同名", "2026-12-01T00:00:00+00:00"),
        rec("6", "u-3", "同名", "2026-12-01T00:00:00+00:00"),
    ])
    early = catgen_chars.resolve(ix, "u-1", "果酱", "resident", "2026-12-03T00:00:00+00:00")
    late = catgen_chars.resolve(ix, "u-1", "果酱", "resident", "2026-12-09T00:00:00+00:00")
    assert early["src"] == "own" and (early["ver"], early["vers"], early["job"]) == (1, 2, "1")
    assert late["ver"] == 2 and late["thumb"] == catgen_chars.THUMB_URL + "2-r.webp"
    assert catgen_chars.resolve(ix, "u-1", "来财", "resident", "2026-12-09") == {"src": "own", "failed": True}
    borrow = catgen_chars.resolve(ix, "u-1", "阿狸", "resident", "2026-12-09", {"u-2": "果果"})
    assert borrow["src"] == "borrow" and borrow["by_name"] == "果果" and borrow["thumb"]
    assert catgen_chars.resolve(ix, "u-1", "同名", "resident", "2026-12-09") == {"src": "borrow", "by": "", "makers": 2}
    assert catgen_chars.resolve(ix, "u-1", "奶糖", "cat_reply", "2026-12-09") == {"src": "cat"}
    assert catgen_chars.resolve(ix, "u-1", "奶糖", "cat_reply", "2026-12-09", breed="小橘") == {"src": "cat", "breed": "小橘"}
    assert catgen_chars.breed_in(json.dumps("- **品种**: Ragdoll\n- **自称**: 我", ensure_ascii=False)) == "Ragdoll"
    assert catgen_chars.cat_look("Ragdoll")["skin"] == catgen_chars.cat_look("布偶猫")["skin"] == "U08"
    assert catgen_chars.cat_head_path("U08.webp").is_file()
    assert catgen_chars.cat_head_path("../app.js") is None and catgen_chars.cat_head_path("breeds.json") is None
    assert catgen_chars.resolve(ix, "u-1", "露西", "resident", "2026-12-09") == {"src": "unknown"}
    spoken = {"阿狸": {"kind": "resident", "id": "a", "at": "1"}, "奶糖": {"kind": "cat_reply", "id": "b", "at": "2"},
              "小橘": {"kind": "cat_reply", "id": "c", "at": "3"}}
    cast = catgen_chars.player_cast(ix, "u-1", spoken, {"u-2": "果果"}, breeds={"b": "蓝猫", "c": "小橘"})
    # own, then borrowed, then cats with a known face (小橘 has none: two skins share the name)
    assert [(f["name"], f["src"]) for f in cast["faces"]] == [("果酱", "own"), ("阿狸", "borrow"), ("奶糖", "cat")]
    assert cast["miss"] == 1


def test_thumb_path_only_serves_listed_pictures(tmp_path):
    (tmp_path / "thumbs").mkdir()
    (tmp_path / "thumbs/1-r.webp").write_bytes(b"x")
    (tmp_path / "secret.webp").write_bytes(b"x")
    assert catgen_chars.thumb_path("1-r.webp", tmp_path).name == "1-r.webp"
    for bad in ("../secret.webp", "..\\secret.webp", "1-r.png", ".webp", ""):
        assert catgen_chars.thumb_path(bad, tmp_path) is None


def test_sessions_and_gallery_carry_the_looks(tmp_path, monkeypatch):
    chars = tmp_path / "chars"
    chars.mkdir()
    (chars / "index.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [
        rec("1", "u-1", "果酱", "2026-12-01T00:00:00+00:00"), rec("2", "u-1", "爱妃", "2026-12-01T00:00:00+00:00")]),
        encoding="utf-8")
    monkeypatch.setenv("CATGEN_CHARS", str(chars))
    with closing(theater_store.connect(str(tmp_path / "t.db"))) as db:
        for i, (at, speaker, kind, said, reply) in enumerate([
                ("2026-12-02T10:00:00+00:00", "果酱", "resident", "", "海风好大"),
                ("2026-12-02T10:01:00+00:00", "果酱", "resident", "还我鱼", "哪条鱼"),
                ("2026-12-02T10:02:00+00:00", "奶糖", "cat_reply", "你好", "喵")]):
            db.execute("INSERT INTO calls (id, path, at, user_id, kind, area, session_id, speaker, player_name, player_text,"
                       " reply_text, version, prompt_key, model, client, platform, dev, request_id, title, snippet, finish,"
                       " error, request, response, output) VALUES (?, ?, ?, 'u-1', ?, 'chat', 'launch', ?, '晓月', ?, ?,"
                       " '', '', '', '', '', 0, '', '', '', '', '', ?, '', '')",
                       (f"{i:016x}", f"p{i}", at, kind, speaker, said, reply,
                        theater_store._pack({"messages": [{"role": "system", "content": "## 你的人设\n- **名字**: 奶糖\n- **品种**: 蓝猫\n"}]})))
        db.commit()
        res = theater_store.list_sessions(db, {})
        p = res["players"][0]
        assert [f["name"] for f in p["cast"]["faces"]] == ["果酱", "爱妃", "奶糖"] and p["cast"]["miss"] == 1
        looks = p["sessions"][0]["looks"]
        assert looks["果酱"]["src"] == "own"
        # a cat: the head icon of the breed its prompt names (theater_static/cat, deploy/build_cat_heads.py)
        assert looks["奶糖"] == {"src": "cat", "breed": "蓝猫", "skin": "02", "thumb": "/theater/media/cat/02.webp"}
        call = theater_store.get_call(db, f"{1:016x}")
        assert call["looks"]["果酱"]["job"] == "1"
        gal = catgen_chars.player_chars(db, catgen_chars.load(), "u-1", theater_store._sessions_of)
        by = {c["name"]: c for c in gal["chars"]}
        assert [c["src"] for c in gal["chars"]] == ["own", "own", "cat"] and gal["player_name"] == "晓月"
        assert by["奶糖"]["thumb"] == "/theater/media/cat/02.webp"
        assert by["果酱"]["calls"] == 2 and by["果酱"]["turns"] == 1 and by["爱妃"]["calls"] == 0
        assert "failed" not in by["果酱"] and by["果酱"]["failures"] == []  # a finished character is not marked failed
        assert by["果酱"]["sessions"][0]["lines"] == [{"who": "them", "text": "海风好大"}, {"who": "me", "text": "还我鱼"},
                                                     {"who": "them", "text": "哪条鱼"}]
