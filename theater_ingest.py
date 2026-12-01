"""Copy new reviewed LLM calls (theater, player chats, sampled background) from the router logs into the review database,
and every call into the cost ledger (llm_ledger: catgen orders, alerts, the daily report); run in a loop by compose."""
import argparse
import time
from contextlib import closing

import llm_ledger
import theater_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", type=int, default=0, help="seconds between rounds (0: run once)")
    args = parser.parse_args()
    while True:
        with closing(theater_store.connect()) as db:
            added = theater_store.ingest(db)
        if added:
            print(f"ai-call ingest: {added} call(s)", flush=True)
        try:
            with closing(llm_ledger.connect()) as ledger:
                written = llm_ledger.run_round(ledger)
            if written:
                print(f"cost ledger: {written} row(s)", flush=True)
        except Exception as exc:  # the review board keeps working when the ledger fails
            print(f"cost ledger round failed: {type(exc).__name__}: {exc}", flush=True)
        if not args.watch:
            return
        time.sleep(args.watch)


if __name__ == "__main__":
    main()
