#!/usr/bin/env python3
"""Create concealed balanced assignments from a frozen roster; no outcome data."""
import argparse
import hashlib
import json
import random
from pathlib import Path


def allocate(unit_ids, kind, seed):
    ids = list(unit_ids)
    if not ids or len(ids) != len(set(ids)) or any(not isinstance(x, str) or not x for x in ids):
        raise ValueError("Roster IDs must be nonempty unique strings")
    pilot = kind.endswith("pilot")
    if pilot and len(ids) != 12:
        raise ValueError("This frozen pilot allocation requires 12 independent units")
    if not pilot and len(ids) % 8:
        raise ValueError("Main allocation requires a multiple of eight independent units")
    if kind == "task_main" and len(ids) not in range(32, 257, 8):
        raise ValueError("Task main size must be selected from the frozen N grid")
    if kind == "audit_main" and len(ids) // 2 not in [12, 24, 36, 48, 72]:
        raise ValueError("Audit main size must be selected from the frozen per-arm grid")
    rng = random.Random(seed)
    rng.shuffle(ids)
    n = len(ids) // 2
    arms = ["human", "ai"] if kind.startswith("task") else ["conventional", "linked"]
    rows = []
    for arm, members in zip(arms, [ids[:n], ids[n:]]):
        orders = ([1, 2, 3, 4] * ((n + 3) // 4))[:n]
        rng.shuffle(orders)
        rows.extend({"unit_id": unit, "arm": arm, "order_id": order}
                    for unit, order in zip(members, orders))
    return sorted(rows, key=lambda row: row["unit_id"])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("kind", choices=["task_pilot", "task_main", "audit_pilot", "audit_main"])
    ap.add_argument("roster", type=Path, help="JSON object containing unit_ids and material_kind")
    ap.add_argument("--seed", type=int, required=True,
                    help="Privately retained real allocation seed; demo seeds are public")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    raw = args.roster.read_bytes()
    roster = json.loads(raw)
    if roster.get("material_kind") not in ["constructed_roster", "frozen_study_roster"]:
        raise ValueError("Declare constructed_roster or frozen_study_roster explicitly")
    result = {"allocation_version": "P14-ALLOC/1.0", "kind": args.kind,
              "material_kind": roster["material_kind"],
              "assignment_design": "complete_balanced_unstratified",
              "roster_sha256": hashlib.sha256(raw).hexdigest(), "seed": args.seed,
              "contains_outcomes": False,
              "assignments": allocate(roster["unit_ids"], args.kind, args.seed)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"assignments": len(result["assignments"]),
                      "material_kind": result["material_kind"], "contains_outcomes": False}))


if __name__ == "__main__":
    main()
