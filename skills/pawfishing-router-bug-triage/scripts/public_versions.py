#!/usr/bin/env python3
"""Resolve public desktop packages against the workstation's Jenkins archives."""
import concurrent.futures
import datetime as dt
import json
import re
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

JOBS = Path("/var/lib/jenkins/jobs")
HOME_DIR = Path.home()
TAP = Path("/var/lib/jenkins/.local/bin/taptap-cli")
MCP = "https://developer.wegame.com/agent/api/wegame-developer-mcp/mcp"


def packaged(folder, prefix, expected=None):
    matches = list(folder.glob(f"*_Player_{prefix}-*.zip"))
    if len(matches) != 1:
        raise ValueError("Jenkins archive missing or ambiguous")
    with zipfile.ZipFile(matches[0]) as archive:
        names = [n for n in archive.namelist() if n.endswith("_Data/StreamingAssets/Version")]
        if len(names) != 1:
            raise ValueError("package version file missing or ambiguous")
        version = archive.read(names[0]).decode("utf-8-sig").strip()
    if expected and matches[0].name != expected:
        raise ValueError("platform filename differs from archive")
    if not matches[0].name.endswith("_" + version + ".zip") or not version.startswith(prefix + "-"):
        raise ValueError("archive version mismatch")
    return "unity-" + version


def steam(demo):
    app = "3777450" if demo else "4821540"
    with urllib.request.urlopen("https://api.steamcmd.net/v1/info/" + app, timeout=20) as response:
        build = str(json.load(response)["data"][app]["depots"]["branches"]["public"]["buildid"])
    pattern = "PawFishing-Demo-Upload-*/builds/*/archive/output" if demo else "PawFishing/builds/*/archive/output"
    for folder in sorted(JOBS.glob(pattern), key=lambda x: x.stat().st_mtime, reverse=True):
        if not (folder / "steam-upload.json").exists():
            continue
        log = folder.parents[1] / "log"
        # Upload receipt is Jenkins-private. Its success line records the identical Build ID.
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 131072))
            if not re.search(rb"Steam upload succeeded: Build ID " + build.encode() + rb"\.", stream.read()):
                continue
        try:
            version = packaged(folder, "steam")
        except PermissionError:
            # Demo build validates the embedded version and archive name before upload.
            if not demo or "Verified both archives: ZIP CRC, version, AppID" not in log.read_text(errors="replace"):
                raise
            item, = folder.glob("*_Player_steam-*.zip")
            version = "unity-" + item.stem.split("_Player_", 1)[1]
        if demo != version.endswith("-demo"):
            raise ValueError("Steam channel mismatch")
        return version, f"Steam AppInfo {app} public Build {build} / {folder.parents[3].name} #{folder.parents[1].name}"
    raise ValueError("public Steam build missing from Jenkins archives")


def taptap():
    proc = subprocess.run([TAP, "package-management", "list-pc-packages", "--dev-id", "272488",
                           "--app-id", "786999", "--page-all", "--page-size", "100", "--json"],
                          capture_output=True, timeout=90, check=True)
    result = json.loads(proc.stdout)["data"]["result"]
    row, = [r for r in result["list"] if r["is_current"] and r["package_id"] == result["current_package_id"]]
    build = re.fullmatch(r"[0-9.]+\+jenkins\.(\d+)", row["version"])[1]
    folder = JOBS / "PawFishing/builds" / build / "archive/output"
    return packaged(folder, "taptap", row["file_name"]), f"TapTap current_package_id {row['package_id']} / Jenkins #{build}"


def wegame():
    helper = HOME_DIR / ".codex/wegame-mcp-headers.py"
    headers = json.loads(subprocess.check_output([helper], timeout=10))
    headers.update({"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "store_get_config", "arguments": {"game_id": "2008872", "tab": "version"}}}
    req = urllib.request.Request(MCP, json.dumps(msg).encode(), headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read().decode()
    if raw.lstrip().startswith("event:") or raw.startswith("data:"):
        raw = next(line[6:] for line in raw.splitlines() if line.startswith("data: "))
    items = json.loads(json.loads(raw)["result"]["content"][0]["text"])["items"]
    row, = [r for r in items if r["branch_name"] == "Default" and r["status"] == "全量版本"]
    match = re.fullmatch(r"pawfishing-jenkins-(\d+)-(\d+)", row["build_name"])
    if not match:
        raise ValueError("unmapped WeGame build")
    source, run = match.groups()
    log = JOBS / f"WeGame/jobs/PawFishing-WeGame-Release-{source}/builds/{run}/log"
    build = str(row["build_id"])
    if not re.search(r"Pack success! build_id=" + re.escape(build) + r"\b", log.read_text(errors="replace")):
        raise ValueError("WeGame receipt mismatch")
    return packaged(JOBS / f"PawFishing/builds/{source}/archive/output", "wegame"), f"WeGame Default Build {build} / Jenkins #{source}"


def main():
    funcs = {"wegame": wegame, "taptap": taptap, "steam_playtest": lambda: steam(False), "steam_demo": lambda: steam(True)}
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    result = {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        pending = {c: pool.submit(func) for c, func in funcs.items()}
        for channel, future in pending.items():
            try:
                version, evidence = future.result()
                result[channel] = dict(confirmed=True, version=version, evidence=evidence, checked_at=stamp)
            except Exception as exc:
                # Platform helpers may carry private authentication in their error bodies.
                print(f"{channel}: {type(exc).__name__}", file=sys.stderr)
                result[channel] = dict(confirmed=False, version="", evidence="公开版本核对失败", checked_at=stamp)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
