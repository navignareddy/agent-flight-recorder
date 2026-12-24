"""Measure root-cause search on the ten planted bugs, with a real model.

uv run python scripts/benchmark.py                    all ten, one after another
uv run python scripts/benchmark.py vague-policy       just this one
"""

import argparse
import json
import random
import sys

from flight_recorder import Store, root_cause
from shop_agent.planted_bugs import BUGS, measure


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help=", ".join(bug.name for bug in BUGS))
    parser.add_argument("--db", default="sqlite:///.afr/benchmark.db")
    parser.add_argument("--model", default="qwen3:1.7b")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--json", help="also append one result per line to this file")
    args = parser.parse_args()
    store = Store(args.db)
    bugs = [bug for bug in BUGS if not args.names or bug.name in args.names]
    correct = 0
    for bug in bugs:
        # Seeded per bug, so running one alone gives the same recordings as running all.
        numbers = random.Random(f"{args.seed} {bug.name}")
        outcome = measure(store, bug, args.model, args.runs, numbers)
        correct += outcome.found
        verdict = "FOUND" if outcome.found else "MISSED"
        print(
            f"{verdict:<7} {bug.name}: planted at step {outcome.planted_step}, search says "
            f"{outcome.search.cause_step}, first difference is {outcome.first_difference}"
        )
        for item in outcome.search.candidates_json:
            swapped, kept = item["swapped"], item["kept"]
            if swapped["runs"]:
                print(
                    f"          step {item['step']} {item['name']}: {swapped['passes']} of "
                    f"{swapped['runs']} swapped, {kept['passes']} of {kept['runs']} kept"
                )
        print(f"          {root_cause.describe(outcome.search)}", flush=True)
        if args.json:
            with open(args.json, "a") as file:
                row = {
                    "bug": bug.name,
                    "found": outcome.found,
                    "planted_step": outcome.planted_step,
                    "search_step": outcome.search.cause_step,
                    "first_difference": outcome.first_difference,
                }
                file.write(json.dumps(row) + "\n")
    print(f"Found {correct} of {len(bugs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
