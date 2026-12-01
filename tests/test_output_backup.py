"""Raw router logs are deleted only after the work machine has a verified copy; databases under output/ never."""
import json
import os
from contextlib import closing

import cleanup_output_retention as retention
import output_backup


def make(root, rel, text="x", age=0):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if age:
        t = path.stat().st_mtime - age
        os.utime(path, (t, t))
    return path


def test_pending_ack_and_changes(tmp_path):
    out = tmp_path / "output"
    log = make(out, "u-1/a.jsonl", "request\n", age=600)
    make(out, "u-1/fresh.jsonl", "now\n")
    make(out, "feedback.sqlite3", "db", age=600)
    with closing(output_backup.connect(tmp_path / "b.db")) as db:
        todo = output_backup.pending(db, root=out)
        assert [e["path"] for e in todo] == ["u-1/a.jsonl"]  # too fresh and databases left out
        bad = dict(todo[0], sha256="0" * 64)
        assert output_backup.ack(db, [bad], root=out) == {"acked": 0, "stale": 1}
        assert output_backup.ack(db, [dict(todo[0], path="../escape")], root=out)["stale"] == 1
        assert output_backup.ack(db, todo, root=out) == {"acked": 1, "stale": 0}
        assert output_backup.pending(db, root=out) == []
        known = output_backup.receipts(db)
        assert output_backup.backed_up(log, known, out)
        log.write_text("request\nresponse\n")  # appended after the copy: pending again
        assert not output_backup.backed_up(log, output_backup.receipts(db), out)
        assert "u-1/a.jsonl" in [e["path"] for e in output_backup.pending(db, min_age=0, root=out)]
        assert not output_backup.backed_up(out / "feedback.sqlite3", known, out)


def run_retention(tmp_path, monkeypatch, **settings):
    out = tmp_path / "output"
    monkeypatch.setenv("OUTPUT_BACKUP_DB", str(tmp_path / "b.db"))
    monkeypatch.setattr(retention, "OUTPUT_DIR", out)
    monkeypatch.setattr(retention, "ARCHIVE_DIR", tmp_path / "archive")
    for key, value in {"MIN_FREE_BYTES": 0, "OUTPUT_MAX_BYTES": 0, "ARCHIVE_EXPIRED_FILES": False, **settings}.items():
        monkeypatch.setattr(retention, key, value)
    retention.run_once()


def test_free_space_guard_only_deletes_backed_up_logs(tmp_path, monkeypatch):
    out = tmp_path / "output"
    saved = make(out, "u-1/saved.jsonl", age=7200)
    unsaved = make(out, "u-1/unsaved.jsonl", age=9000)
    database = make(out, "feedback.sqlite3", age=99999)
    with closing(output_backup.connect(tmp_path / "b.db")) as db:
        output_backup.ack(db, [e for e in output_backup.pending(db, root=out) if e["path"] == "u-1/saved.jsonl"], root=out)
    run_retention(tmp_path, monkeypatch, MIN_FREE_BYTES=1 << 60)  # the disk is "always" too full
    assert not saved.exists() and unsaved.exists() and database.exists()
    with closing(output_backup.connect(tmp_path / "b.db")) as db:
        output_backup.forget_missing(db, out)
        assert output_backup.receipts(db) == {}


def test_age_and_size_limits_keep_unbacked_logs(tmp_path, monkeypatch):
    out = tmp_path / "output"
    old_saved = make(out, "u-1/old.jsonl", age=40 * 86400)
    old_unsaved = make(out, "u-2/old.jsonl", age=40 * 86400)
    with closing(output_backup.connect(tmp_path / "b.db")) as db:
        output_backup.ack(db, [e for e in output_backup.pending(db, root=out) if e["path"] == "u-1/old.jsonl"], root=out)
    run_retention(tmp_path, monkeypatch, OUTPUT_MAX_BYTES=1)
    assert not old_saved.exists() and old_unsaved.exists()


def test_cli_round_trip(tmp_path, monkeypatch, capsys):
    out = tmp_path / "output"
    make(out, "u-1/a.jsonl", age=600)
    monkeypatch.setenv("OUTPUT_DIR", str(out))
    monkeypatch.setenv("OUTPUT_BACKUP_DB", str(tmp_path / "b.db"))
    monkeypatch.setattr("sys.argv", ["output_backup.py", "pending"])
    output_backup.main()
    todo = json.loads(capsys.readouterr().out)
    monkeypatch.setattr("sys.argv", ["output_backup.py", "ack"])
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(todo)))
    output_backup.main()
    assert json.loads(capsys.readouterr().out) == {"acked": 1, "stale": 0}
    monkeypatch.setattr("sys.argv", ["output_backup.py", "status"])
    output_backup.main()
    assert json.loads(capsys.readouterr().out)["pending"] == 0
