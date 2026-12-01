"""Which router output logs have been copied to the work machine, so the retention job only ever deletes those.

The work machine (tools/pull_output_backup.py, run by its task scheduler) asks for `pending` files, copies them with
tar over ssh, checks each file's SHA-256, then sends the verified list back to `ack`. A file counts as backed up while
its size and mtime still match the receipt: a log appended to after the copy (session files are rewritten) is pending
again. Databases kept under output/ (feedback.sqlite3, diagnostic_reports.sqlite3) are live state, not logs: never
listed, never deleted.

    python3 output_backup.py pending [--min-age 120] [--limit 5000]   → JSON [{path, size, mtime_ns, sha256}]
    python3 output_backup.py ack < verified.json                       → JSON {acked, stale}
    python3 output_backup.py status                                    → JSON counts
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = """CREATE TABLE IF NOT EXISTS backed_up (
    path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, sha256 TEXT NOT NULL, at TEXT NOT NULL)"""
DB_SUFFIXES = (".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".sqlite3-journal", ".db", ".db-wal", ".db-shm", ".lock")


def output_dir():
    return Path(os.getenv("OUTPUT_DIR") or HERE / "output")


def connect(path=None):
    db_path = Path(path or os.getenv("OUTPUT_BACKUP_DB") or HERE / "data" / "output_backup.sqlite3")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path, timeout=30)
    db.execute(SCHEMA)
    return db


def is_log(path):
    """Router logs are files under output/; the databases kept there are not."""
    return not path.name.endswith(DB_SUFFIXES) and not path.name.startswith(".")


def log_files(root=None):
    root = root or output_dir()
    if not root.exists():
        return []
    return [p for p in root.rglob("*") if p.is_file() and is_log(p)]


def rel(path, root=None):
    return path.relative_to(root or output_dir()).as_posix()


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def receipts(db):
    return {path: (size, mtime) for path, size, mtime in db.execute("SELECT path, size, mtime_ns FROM backed_up")}


def backed_up(path, known, root=None):
    """Whether `path` as it is now has a receipt (same size and mtime). Databases count as never backed up."""
    if not is_log(path):
        return False
    try:
        st = path.stat()
    except FileNotFoundError:
        return True  # already gone: nothing to protect
    return known.get(rel(path, root)) == (st.st_size, st.st_mtime_ns)


def pending(db, min_age=120, limit=5000, root=None, now=None):
    root = root or output_dir()
    known, now = receipts(db), now or time.time()
    out = []
    for path in sorted(log_files(root), key=lambda p: p.stat().st_mtime):
        try:
            st = path.stat()
            if now - st.st_mtime < min_age or known.get(rel(path, root)) == (st.st_size, st.st_mtime_ns):
                continue
            out.append({"path": rel(path, root), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha256(path)})
        except FileNotFoundError:
            continue
        if len(out) >= limit:
            break
    return out


def ack(db, entries, root=None):
    """Record the work machine's verified copies; entries whose file changed since (or vanished) are not recorded."""
    root = root or output_dir()
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    acked = stale = 0
    for e in entries:
        path = (root / e["path"]).resolve()
        if root.resolve() not in path.parents:
            stale += 1
            continue
        try:
            st = path.stat()
        except FileNotFoundError:
            stale += 1
            continue
        if (st.st_size, st.st_mtime_ns) != (int(e["size"]), int(e["mtime_ns"])) or sha256(path) != e["sha256"]:
            stale += 1
            continue
        db.execute("INSERT OR REPLACE INTO backed_up VALUES (?,?,?,?,?)",
                   (e["path"], st.st_size, st.st_mtime_ns, e["sha256"], at))
        acked += 1
    db.commit()
    return {"acked": acked, "stale": stale}


def forget_missing(db, root=None):
    """Drop receipts of files that are gone (deleted after backup), keeping the ledger small."""
    root = root or output_dir()
    gone = [p for (p,) in db.execute("SELECT path FROM backed_up") if not (root / p).exists()]
    db.executemany("DELETE FROM backed_up WHERE path = ?", [(p,) for p in gone])
    db.commit()
    return len(gone)


def status(db, root=None):
    known = receipts(db)
    files = log_files(root)
    done = [p for p in files if backed_up(p, known, root)]
    waiting = [p for p in files if p not in done]
    oldest = min((p.stat().st_mtime for p in waiting), default=None)
    return {"files": len(files), "backed_up": len(done), "pending": len(waiting),
            "pending_bytes": sum(p.stat().st_size for p in waiting),
            "oldest_pending_hours": round((time.time() - oldest) / 3600, 1) if oldest else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["pending", "ack", "status"])
    parser.add_argument("--min-age", type=int, default=120, help="skip files written in the last N seconds")
    parser.add_argument("--limit", type=int, default=5000)
    args = parser.parse_args()
    with closing(connect()) as db:
        if args.action == "pending":
            result = pending(db, args.min_age, args.limit)
        elif args.action == "ack":
            result = ack(db, json.load(sys.stdin))
        else:
            result = status(db)
    json.dump(result, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
