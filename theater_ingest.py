"""Copy new little-theater calls from the router logs into the review database (run in a loop by compose)."""
import argparse
import time
from contextlib import closing

import theater_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", type=int, default=0, help="seconds between rounds (0: run once)")
    args = parser.parse_args()
    while True:
        with closing(theater_store.connect()) as db:
            added = theater_store.ingest(db)
        if added:
            print(f"theater ingest: {added} call(s)", flush=True)
        if not args.watch:
            return
        time.sleep(args.watch)


if __name__ == "__main__":
    main()
