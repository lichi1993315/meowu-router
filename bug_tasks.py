"""JSON CLI for the skill. Each update must name the revision actually reviewed."""
import argparse
import json
import sys
from contextlib import closing

import bug_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "get", "health", "update"])
    args = parser.parse_args()
    req = json.load(sys.stdin)
    if not isinstance(req, dict):
        parser.error("expected an object")
    with closing(bug_store.connect()) as db:
        if args.action == "list":
            result = bug_store.list_bugs(db, **{"latest": True, **req})
        elif args.action == "health":
            import bug_feishu
            result = {**bug_store.health(db), "mirror": bug_feishu.status(db)}
        elif args.action == "get":
            result = bug_store.get_bug(db, req["id"])
            if result is None:
                parser.error("unknown bug")
        else:
            result = bug_store.update_bug(db, req["id"], req["action"], req["actor"], **req["fields"])
            result = {k: result[k] for k in ("id", "status", "revision")}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
