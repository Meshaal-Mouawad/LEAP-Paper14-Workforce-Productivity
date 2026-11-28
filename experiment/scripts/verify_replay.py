#!/usr/bin/env python3
"""Check the published experiment files and replay the scores with recorded responses."""

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory


def read(path):
    return json.loads(path.read_bytes(), parse_float=Decimal)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hundredths(numerator, denominator):
    return round(Decimal(numerator) / denominator, 2)


def labour_minutes(intervals, activities):
    events = defaultdict(lambda: defaultdict(int))
    for worker, start, end, activity in intervals:
        if activity in activities:
            events[worker][start] += 1
            events[worker][end] -= 1
    minutes = 0
    for worker_events in events.values():
        active = 0
        previous = None
        for now in sorted(worker_events):
            if active:
                minutes += now - previous
            active += worker_events[now]
            previous = now
    return minutes


def reference(case):
    cutoff = case["cutoff_day"]
    if case["type"] == "queue":
        eligible = (row for row in case["revisions"] if row[2] == "approved" and row[3] <= cutoff)
        source, _, _, _, counts = max(eligible, key=lambda row: row[1])
        accepted = counts["processed"] - counts["returned"]
        delta = counts["incoming"] - accepted
        return {
            "source": source, "net": accepted, "net_pct": hundredths(100 * accepted, counts["incoming"]),
            "close": counts["opening"] + delta, "change": delta,
            "change_pct": hundredths(100 * delta, counts["opening"]), "returns_rule": "once",
            "trend": "build" if delta > 0 else "draw" if delta < 0 else "flat",
        }
    decisions = defaultdict(list)
    for task, day, ruling in case["decisions"]:
        if day <= cutoff:
            decisions[task].append((day, ruling))
    accepted = sum(max(history)[1] == "accept" for history in decisions.values())
    production = labour_minutes(case["intervals"], {"produce"})
    operational = labour_minutes(case["intervals"], {"produce", "verify", "correct", "close"})
    return {
        "accepted": accepted, "production_minutes": production, "all_minutes": operational,
        "extra_minutes": operational - production, "prod_rate": hundredths(60 * accepted, production),
        "full_rate": hundredths(60 * accepted, operational),
        "boundary_effect": "lower" if operational > production else "equal", "source": case["ledger_id"],
    }


def verify(root):
    cases = read(root / "private/cases.json")
    keys = read(root / "private/keys.json")
    require(len(cases) == len(keys) == 36 and cases.keys() == keys.keys(), "Invalid frozen case/key set")
    for ident, case in cases.items():
        require(reference(case) == keys[ident], f"Independently computed key differs: {ident}")

    with TemporaryDirectory() as temp:
        output = Path(temp)
        subprocess.run([sys.executable, str(root / "scripts/analyse.py"), "--root", str(root),
                        "--output", str(output)], check=True, stdout=subprocess.PIPE)
        names = ("summary.json", "endpoints.csv")
        for name in names:
            require((root / "results" / name).read_bytes() == (output / name).read_bytes(),
                    f"Replayed output has changed: {name}")

    summary = read(root / "results/summary.json")
    return {"independently_verified_case_keys": len(cases), "byte_identical_outputs": list(names),
            "prefreeze_files": summary["integrity"]["verified_prefreeze_files"],
            "verified_packet_receipts": summary["integrity"]["verified_packet_receipts"],
            "verified_response_receipts": summary["integrity"]["verified_response_receipts"],
            "model_calls_made_by_replay": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    print(json.dumps(verify(parser.parse_args().root.resolve()), indent=2))


if __name__ == "__main__":
    main()
