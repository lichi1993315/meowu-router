"""Back up the router's raw output logs to the NAS; run every 10 minutes by its systemd user timer
(deploy/nas/paw-router-output-logs.*, next to the other router archives in /home/pc/hdd/router-archive).

1. ask the server which logs are not backed up yet (output_backup.py pending: path, size, mtime, SHA-256),
2. copy them in one tar.gz over ssh into <dest>/<YYYY>/<MM>/output-<Beijing time>.tar.gz,
3. check every copied file's SHA-256 against the server's list,
4. send the verified ones back (output_backup.py ack): only then may the server's retention job delete them.

An interrupted run leaves no receipt, so the files stay on the server and are copied again next time.

    python3 tools/pull_output_backup.py [--dest /home/pc/hdd/router-archive/output-logs] [--host paw-router-analytics]
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import shutil
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

REMOTE = "/root/develop/router"
MIN_FREE = 20 * 1024 ** 3  # same floor as the NAS's other router archives
BEIJING = timezone(timedelta(hours=8))


def ssh(host, command, data=None):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, command],
                       input=data, capture_output=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"ssh {command[:60]!r} failed: {r.stderr.decode(errors='replace')[:400]}")
    return r.stdout


def log(dest, message):
    line = f"{datetime.now(BEIJING):%Y-%m-%d %H:%M:%S} {message}"
    print(line, flush=True)
    with open(dest / "pull.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def pull_once(host, dest, limit):
    """One batch; returns how many logs were backed up (0: nothing pending)."""
    todo = json.loads(ssh(host, f"cd {REMOTE} && python3 output_backup.py pending --limit {limit}"))
    if not todo:
        return 0
    now = datetime.now(BEIJING)
    folder = dest / f"{now:%Y}" / f"{now:%m}"
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"output-{now:%Y%m%d-%H%M%S}.tar.gz"
    part = final.with_suffix(".gz.part")
    names = "".join(e["path"] + "\0" for e in todo).encode()
    with open(part, "wb") as f:
        f.write(ssh(host, f"cd {REMOTE}/output && tar czf - --null -T -", names))
        f.flush()
        os.fsync(f.fileno())
    expected = {e["path"]: e for e in todo}
    verified = []
    with tarfile.open(part, "r:gz") as tar:
        for member in tar:
            e = expected.get(member.name)
            if not e or not member.isfile():
                continue
            digest = hashlib.sha256(tar.extractfile(member).read()).hexdigest()
            if digest == e["sha256"] and member.size == e["size"]:
                verified.append(e)
    part.replace(final)
    with open(dest / "index.jsonl", "a", encoding="utf-8") as f:
        for e in verified:
            f.write(json.dumps({"archive": final.relative_to(dest).as_posix(), "path": e["path"], "size": e["size"],
                                "sha256": e["sha256"]}, ensure_ascii=False) + "\n")
    result = json.loads(ssh(host, f"cd {REMOTE} && python3 output_backup.py ack", json.dumps(verified).encode()))
    log(dest, f"{final.name}: listed {len(todo)}, verified {len(verified)}, acked {result['acked']}, "
              f"changed since listing {result['stale'] + len(todo) - len(verified)}, {final.stat().st_size} bytes")
    return len(verified)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", default=os.getenv("ROUTER_BACKUP_DIR", "/home/pc/hdd/router-archive/output-logs"))
    parser.add_argument("--host", default=os.getenv("ROUTER_BACKUP_HOST", "paw-router-analytics"))
    parser.add_argument("--limit", type=int, default=5000, help="logs per batch")
    args = parser.parse_args()
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    import fcntl  # the NAS is Linux; one run at a time
    with open(dest / ".lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another backup run is active", flush=True)
            return
        try:
            if shutil.disk_usage(dest).free < MIN_FREE:
                raise RuntimeError("backup disk below 20 GiB free")
            for _ in range(20):  # a backlog after the NAS was off comes down in batches
                if pull_once(args.host, dest, args.limit) < args.limit:
                    break
        except Exception as exc:  # systemd shows the failure; the reason also goes to pull.log
            log(dest, f"FAILED: {exc}")
            sys.exit(1)


if __name__ == "__main__":
    main()
