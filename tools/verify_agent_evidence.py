#!/usr/bin/env python3
"""Recompute task acceptance, critical grades and wrapper durations from released agent records."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(data):
    with (data / "task_index.csv").open(encoding="utf-8", newline="") as handle:
        tasks = list(csv.DictReader(handle))
    grades_a = load(data / "evaluation/AD/grades.json")
    grades_b = load(data / "evaluation/AE/grades.json")
    final = load(data / "evaluation/AF/adjudication.json")
    scope = load(data / "measurement_scope.json")
    expected = load(data / "record_receipt.json")
    ids = {task["blinded_endpoint"] for task in tasks}
    check(len(tasks) == len(ids) == 48, "Expected 48 unique task endpoints")
    check(all(set(records) == ids for records in (grades_a, grades_b, final, scope)),
          "Grade, adjudication or measurement scopes do not match the task register")
    check(len({(t['pair'], t['form']) for t in tasks}) == 48, "Duplicate dyad/form")

    counts = Counter()
    by_form = defaultdict(Counter)
    orders = defaultdict(list)
    failures = []
    endpoint_hashes = set()
    for task in tasks:
        endpoint = task["blinded_endpoint"]
        path = data / "pairs" / task["pair"] / task["form"]
        check((data / task["path"]).resolve() == path.resolve(), f"Task path mismatch: {endpoint}")
        digest = hashlib.sha256((path / "endpoint.txt").read_bytes()).hexdigest()
        endpoint_hashes.add(digest)
        record = load(path / "task_record.json")
        first_review = load(path / "first_review.json")
        first, second, adjudicated = grades_a[endpoint], grades_b[endpoint], final[endpoint]
        check(digest == task["sha256"] == record["endpoint_sha256"] == record["first_sha256"]
              == first["endpoint_sha256"] == second["endpoint_sha256"] == adjudicated["endpoint_sha256"],
              f"Endpoint or recorded digest differs: {endpoint}")
        check(record["record_kind"] == "agent execution" and record["producer"] == task["producer"]
              and record["reviewer"] == task["reviewer"] and record["task"] == task["form"],
              f"Task assignment differs: {endpoint}")
        accepted = first_review["decision"] == record["final_decision"] == task["first_decision"] == task["final_decision"] == "accept"
        a, b = first["items"], second["items"]
        check(a.keys() == b.keys(), f"Grading criteria differ: {endpoint}")
        disagreements = {item for item in a if a[item]["pass"] != b[item]["pass"]}
        decisions = adjudicated["disagreements"]
        check(disagreements == decisions.keys() and len(disagreements) == int(task["critical_disagreements"]),
              f"Unreconciled grade disagreement: {endpoint}")
        for item in disagreements:
            check((decisions[item]["AD"], decisions[item]["AE"]) == (a[item]["pass"], b[item]["pass"]),
                  f"Adjudication refers to different grades: {endpoint}/{item}")
        passed = all(decisions[item]["final"] if item in disagreements else a[item]["pass"] for item in a)
        check(passed == adjudicated["all_critical_pass"] == bool(int(task["K"]))
              and bool(accepted and passed) == bool(int(task["A_times_K"])), f"Critical quality differs: {endpoint}")
        observed = scope[endpoint]
        check(observed["human_person_effort_ms"] is None
              and not observed["actor_intervals_recorded"], f"Unexpected observed person-time: {endpoint}")
        counts.update(accepted=int(accepted), critical_pass=int(passed), critical_items=len(a), agreements=len(a)-len(disagreements))
        by_form[task["form"]].update(tasks=1, accepted=int(accepted), critical_pass=int(passed), disagreements=len(disagreements))
        orders[task["pair"]].append((int(task["sequence"]), task["form"]))
        if not passed:
            failures.append(endpoint)

    counts.update(tasks=len(tasks), pairs=len(orders), unique_endpoints=len(endpoint_hashes))
    order_counts = Counter("/".join(form for _, form in sorted(order)) for order in orders.values())
    calls = Counter()
    durations = Counter()
    paths = sorted((data / "coordinator/calls").rglob("receipt.json"))
    for path in paths:
        receipt = load(path)
        monotonic_ns = receipt["end_monotonic_ns"] - receipt["start_monotonic_ns"]
        wall_start = datetime.fromisoformat(receipt["start_utc"])
        wall_end = datetime.fromisoformat(receipt["end_utc"])
        wall_ms = round((wall_end - wall_start).total_seconds() * 1000)
        check(monotonic_ns >= 0 and wall_ms >= 0, f"Invalid invocation duration: {path.name}")
        status = "success" if receipt["returncode"] == 0 else "failed"
        calls[status] += 1
        durations.update(monotonic_ns=monotonic_ns, wall_ms=wall_ms)

    computed = {
        **counts,
        "wrapper_attempt_counts": dict(calls),
        "wrapper_elapsed_monotonic_ns": durations["monotonic_ns"],
        "wrapper_elapsed_ms": durations["wall_ms"],
        "task_order_counts": dict(order_counts),
        "by_form": {form: dict(values) for form, values in sorted(by_form.items())},
        "failed_endpoints": sorted(failures),
    }
    for field, value in computed.items():
        check(value == expected[field], f"Released record receipt differs: {field}")
    return {"evidence_class": "observed AI-agent run", "human_person_time_observations": 0,
            "no_ai_control_arms": 0, **computed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path,
                        default=Path(__file__).resolve().parents[1] / "evidence/agent_returns")
    args = parser.parse_args()
    print(json.dumps(verify(args.data), indent=2))


if __name__ == "__main__":
    main()
