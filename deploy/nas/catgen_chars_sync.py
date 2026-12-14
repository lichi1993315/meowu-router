#!/usr/bin/env python3
"""Send the list of player-made characters (catgen `?type=player`) and a small picture of each to the router, so the
/theater board can show who a player talked to (catgen_chars.py).

catgen keeps each order in `<data>/players/jobs/<id>/` (`job.json`, the finished `preview.png`, the player's own
`photo.png` / `reference.png`). The router cannot reach the LAN, so this runs on the NAS next to catgen_cost_sync.py,
writes `index.jsonl` (one character order per line) and `thumbs/<id>-<rev>.webp` (the preview, at most THUMB px) into a
local folder and mirrors that folder into the router's `data/catgen_chars/` with rsync over SSH.

Only what the board shows leaves the NAS: no uploaded photo, IP address, account key or player name (the board has
the names from the chats).

    python3 catgen_chars_sync.py                # build the folder, print a summary
    python3 catgen_chars_sync.py --push         # and mirror it to the router
    python3 catgen_chars_sync.py --out DIR      # build into DIR instead (local dev)
"""
import argparse
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.getenv("CATGEN_DATA", "/home/pc/hdd/develop/cat-reskin-server/data"))
OUT = Path(os.getenv("CATGEN_CHARS_OUT", str(Path.home() / ".cache/router-catgen-chars")))
HOST = os.getenv("ROUTER_SSH_HOST", "paw-router-analytics")
ROUTER_DIR = os.getenv("ROUTER_DIR", "/root/develop/router")
THUMB = 256


def _iso(ms):
    return (datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")
            if isinstance(ms, (int, float)) and ms > 0 else "")


def record_of(job):
    """One line of index.jsonl for a player order, or None when it is not a real character order of a known player."""
    source = job.get("source") or {}
    user_id = str(source.get("playerId") or "").strip()
    state = job.get("state")
    if not job.get("id") or job.get("dryRun") or not user_id or state not in ("done", "failed"):
        return None
    version = str(source.get("version") or "")
    package = job.get("package") if isinstance(job.get("package"), dict) else {}
    preview = job.get("preview") if isinstance(job.get("preview"), dict) else {}
    return {
        "id": job["id"], "code": str(package.get("code") or job.get("code") or ""),
        "user_id": user_id, "name": str(job.get("name") or package.get("name") or "").strip(),
        "state": state, "created": _iso(job.get("created")), "ended": _iso(job.get("ended")),
        "client": str(source.get("client") or ""), "client_version": version,
        "dev": bool(job.get("rehearse")) or any(w in version for w in ("preview", "test", "dev")),
        "rev": str(preview.get("rev") or ""),
    }


def make_thumb(src, dst):
    from PIL import Image  # on the NAS (python3-pil); only needed when there are new pictures
    with Image.open(src) as im:
        im.thumbnail((THUMB, THUMB))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA")
        tmp = dst.with_suffix(".tmp")
        im.save(tmp, "WEBP", quality=82, method=4)
        tmp.replace(dst)


def build(data=DATA, out=OUT):
    """Write out/index.jsonl and the pictures it names; drop pictures no line names. Returns the records."""
    thumbs = out / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    records, keep = [], set()
    for file in sorted((data / "players" / "jobs").glob("*/job.json")):
        try:
            job = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rec = record_of(job) if isinstance(job, dict) else None
        if not rec:
            continue
        rec["thumb"] = ""
        preview = file.parent / "preview.png"
        if rec["state"] == "done" and rec["rev"] and preview.is_file():
            name = f"{rec['id']}-{rec['rev']}.webp"
            dst = thumbs / name
            try:
                if not dst.is_file():
                    make_thumb(preview, dst)
                rec["thumb"] = name
                keep.add(name)
            except Exception as err:  # a broken picture must not stop the list
                print(f"thumb {rec['id']}: {err}", flush=True)
        records.append(rec)
    for old in thumbs.iterdir():
        if old.name not in keep:
            old.unlink()
    tmp = out / "index.jsonl.tmp"
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    tmp.replace(out / "index.jsonl")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true", help="mirror the folder to the router over SSH")
    parser.add_argument("--out", help="build into this folder instead of %s" % OUT)
    args = parser.parse_args()
    out = Path(args.out) if args.out else OUT
    records = build(DATA, out)
    print(f"catgen chars: {len(records)} order(s), {sum(1 for r in records if r['thumb'])} picture(s) in {out}", flush=True)
    if args.push:
        # thumbs first, then the index (rsync renames each file into place), so the board never names a missing picture
        ssh = "ssh -o BatchMode=yes -o ConnectionAttempts=3 -o ConnectTimeout=8"
        dest = f"{HOST}:{ROUTER_DIR}/data/catgen_chars/"
        subprocess.run(["ssh", "-o", "BatchMode=yes", HOST, f"mkdir -p {ROUTER_DIR}/data/catgen_chars/thumbs"],
                       check=True, timeout=60)
        subprocess.run(["rsync", "-a", "--chmod=F644,D755", "-e", ssh, f"{out}/thumbs/", dest + "thumbs/"],
                       check=True, timeout=600)
        subprocess.run(["rsync", "-a", "--chmod=F644", "-e", ssh, f"{out}/index.jsonl", dest], check=True, timeout=120)
        subprocess.run(["rsync", "-a", "--delete", "--chmod=F644,D755", "-e", ssh, f"{out}/thumbs/", dest + "thumbs/"],
                       check=True, timeout=600)
        print("catgen chars: sent", flush=True)


if __name__ == "__main__":
    main()
