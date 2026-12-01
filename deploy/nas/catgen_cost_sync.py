#!/usr/bin/env python3
"""Copy catgen's per-order costs (player characters, cat skins) from the NAS to the router's cost ledger.

catgen (`cat-reskin-server`, http://192.168.2.106:8790/?type=player) writes each order's own estimate into
`<data>/players/jobs/<id>/job.json` → `metrics.estimatedCost` (Codex tokens + Meowa image credits, in CNY). The router
cannot reach the LAN, so this runs on the NAS (paw-router-catgen-costs.timer), turns the finished orders into one JSON
line each and pipes them over SSH into `data/catgen_costs.jsonl`, which the theater-ingest loop reads into the ledger.

Only what the ledger needs leaves the NAS: no IP address, player name or account key.

    python3 catgen_cost_sync.py            # print the lines
    python3 catgen_cost_sync.py --push     # send them to the router (atomic replace)
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DATA = Path(os.getenv("CATGEN_DATA", "/home/pc/hdd/develop/cat-reskin-server/data"))
# catgen's own code: orders without a stored estimate are priced by its summarizeJobMetrics, as its page does
APP = Path(os.getenv("CATGEN_APP", "/home/pc/hdd/develop/cat-reskin-server/app"))
NODE = os.getenv("NODE", "node")
SUMMARIZE = r"""
import fs from 'node:fs'; import path from 'node:path'; import { pathToFileURL } from 'node:url';
const [app, data] = process.argv.slice(1);
const { summarizeJobMetrics } = await import(pathToFileURL(path.join(app, 'tools/catgen/turn-metrics.mjs')));
const read = (f) => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return {}; } };
const out = {};
for (const [id, dir, kind] of JSON.parse(fs.readFileSync(0, 'utf8'))) {
  const job = read(path.join(dir, 'job.json'));
  const cfg = read(path.join(data, kind === 'player' ? 'players/config.json' : 'config.json'));
  const log = ['codex.jsonl', 'log.jsonl'].map((n) => path.join(dir, n)).find((f) => fs.existsSync(f));
  try { out[id] = summarizeJobMetrics(job, { pricing: cfg.pricing, logPath: log, defaultModel: cfg.model }); } catch {}
}
process.stdout.write(JSON.stringify(out));
"""
HOST = os.getenv("ROUTER_SSH_HOST", "paw-router-analytics")
ROUTER_DIR = os.getenv("ROUTER_DIR", "/root/develop/router")
# turn-metrics.mjs defaults, for orders written before it stored its own estimate
CODEX_USD = {"input": 2.5, "cached": 0.25, "output": 15.0}
CREDIT_USD = 0.03
USD_TO_CNY = 7.25
FINISHED = {"done", "failed", "error", "cancelled", "canceled", "stopped"}


def _estimate(tokens, credits):
    uncached = tokens.get("uncachedInput", max(0, (tokens.get("input") or 0) - (tokens.get("cachedInput") or 0)))
    llm = (uncached * CODEX_USD["input"] + (tokens.get("cachedInput") or 0) * CODEX_USD["cached"]
           + (tokens.get("output") or 0) * CODEX_USD["output"]) / 1e6
    return round((llm + (credits or 0) * CREDIT_USD) * USD_TO_CNY, 4)


def order_of(job, kind):
    """One ledger line for a finished, real order, or None."""
    if job.get("dryRun") or job.get("state") not in FINISHED:
        return None
    metrics = job.get("metrics") or {}
    tokens = metrics.get("tokens") or {}
    credits = (metrics.get("credits") or {}).get("net")
    if credits is None:
        credits = (job.get("cost") or {}).get("net")
    estimate = metrics.get("estimatedCost") or {}
    total = estimate.get("totalCny")
    if total is None and (tokens or credits):
        total = _estimate(tokens, credits)
    source = job.get("source") or {}
    version = str(source.get("version") or "")
    return {
        "id": job["id"], "type": kind, "code": job.get("code") or "", "state": job.get("state"),
        "created": job.get("created"), "ended": job.get("ended") or job.get("created"),
        "model": metrics.get("model") or (job.get("execution") or {}).get("model") or "",
        "tokens": {"input": tokens.get("input") or 0, "cached": tokens.get("cachedInput") or 0,
                   "output": tokens.get("output") or 0},
        "credits": credits or 0, "llm_usd": estimate.get("llmUsd"), "image_usd": estimate.get("imageUsd"),
        "total_cny": total, "duration_ms": metrics.get("durationMs"),
        "player_id": source.get("playerId") or "", "client": source.get("client") or "",
        "client_version": version, "skill": job.get("skillRevision") or "",
        # cat skins are made by the team; preview / test builds are not players
        "dev": kind != "player" or bool(job.get("rehearse")) or any(w in version for w in ("preview", "test", "dev")),
    }


def summarize(pending, data=DATA, app=APP):
    """{job id: metrics} from catgen's summarizeJobMetrics for jobs that stored none; {} when node is unavailable."""
    if not pending or not (app / "tools/catgen/turn-metrics.mjs").is_file():
        return {}
    try:
        r = subprocess.run([NODE, "--input-type=module", "-e", SUMMARIZE, str(app), str(data)], timeout=300,
                           input=json.dumps(pending).encode(), capture_output=True, check=True)
        return json.loads(r.stdout or b"{}")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"catgen metrics fallback failed: {type(exc).__name__}", file=sys.stderr)
        return {}


def collect(data=DATA, app=APP):
    jobs = []
    for kind, folder in (("player", data / "players" / "jobs"), ("cat", data / "jobs")):
        for file in sorted(folder.glob("*/job.json")) if folder.is_dir() else []:
            try:
                job = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(job, dict) and job.get("id") and job.get("kind", "codex") == "codex" or kind == "player":
                jobs.append((job, kind, file.parent))
    pending = [[j["id"], str(d), k] for j, k, d in jobs
               if j.get("id") and not j.get("dryRun") and not (j.get("metrics") or {}).get("estimatedCost")]
    computed = summarize(pending, data, app)
    out = []
    for job, kind, _ in jobs:
        if job.get("id") in computed and computed[job["id"]]:
            job = {**job, "metrics": computed[job["id"]]}
        order = order_of(job, kind) if job.get("id") else None
        if order:
            out.append(order)
    return out


REMOTE = ("cd {dir} && t=$(mktemp data/catgen_costs.XXXXXX) && trap 'rm -f \"$t\"' EXIT && cat > \"$t\""
          " && python3 -c 'import json,sys; [json.loads(l) for l in open(sys.argv[1])]' \"$t\""
          " && chmod 644 \"$t\" && mv \"$t\" data/catgen_costs.jsonl")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true", help="send to the router over SSH")
    args = parser.parse_args()
    lines = "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in collect())
    if not args.push:
        sys.stdout.write(lines)
        return
    subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectionAttempts=3", "-o", "ConnectTimeout=8", HOST,
                    REMOTE.format(dir=ROUTER_DIR)], input=lines.encode(), check=True, timeout=120)
    print(f"catgen costs: {lines.count(chr(10))} order(s) sent", flush=True)


if __name__ == "__main__":
    main()
