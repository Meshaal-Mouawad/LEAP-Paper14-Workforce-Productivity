#!/usr/bin/env python3
"""Validate and reconcile P14 work records. Structural checks are not human validation."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import jsonschema

SCHEMA_VERSION = "P14-WORK/0.1"
DEFAULT_SCHEMA = Path(__file__).resolve().parents[1] / "protocol/work_record.schema.json"
ACTIVE = {"active", "attended_wait"}


class RecordError(ValueError):
    """An invalid record must not silently produce a point estimate."""


def require(condition, message):
    if not condition:
        raise RecordError(message)


def index(rows, key):
    result = {}
    for row in rows:
        require(row[key] not in result, f"Duplicate {key}: {row[key]}")
        result[row[key]] = row
    return result


def uncovered(start, end, spans):
    """Return uncovered half-open spans without counting overlap twice."""
    cursor, gaps = start, []
    for a, b in sorted(spans):
        a, b = max(start, a), min(end, b)
        if b <= a:
            continue
        if a > cursor:
            gaps.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append([cursor, end])
    return gaps


def load_aic(paths):
    documents = {}
    for path in paths:
        raw = Path(path).read_bytes()
        value = json.loads(raw)
        require(value.get("profile") == "LEAP-AIC/0.2", "Unexpected AIC profile")
        documents[hashlib.sha256(raw).hexdigest()] = value
    return documents


def reconcile(record, schema_path=None, aic_paths=(), evidence_root=None):
    record = copy.deepcopy(record)
    schema = json.loads(Path(schema_path or DEFAULT_SCHEMA).read_text())
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(record),
                    key=lambda e: str(list(e.path)))
    if errors:
        raise RecordError("Schema: " + "; ".join(
            f"{list(e.path)}: {e.message}" for e in errors[:8]))
    def integer_milliseconds(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key.endswith("_ms") and item is not None:
                    require(type(item) is int, "Milliseconds must be stored as integers")
                integer_milliseconds(item)
        elif isinstance(value, list):
            for item in value:
                integer_milliseconds(item)
    integer_milliseconds(record)
    actors = index(record["actors"], "actor_id")
    dyads = index(record["dyads"], "dyad_id")
    tasks = index(record["tasks"], "task_id")
    index(record["tasks"], "contribution_id")
    versions = index(record["versions"], "version_id")
    intervals = index(record["intervals"], "interval_id")
    decisions = index(record["acceptance_decisions"], "decision_id")
    sources = index(record["evidence_sources"], "source_id")
    index(record["capture_gaps"], "gap_id")
    index(record["latencies"], "latency_id")
    aic_documents = load_aic(aic_paths)
    membership = {}
    for dyad in dyads.values():
        for actor_id in dyad["actor_ids"]:
            require(actor_id in actors, f"Unknown actor {actor_id}")
            require(actor_id not in membership, "An operational actor belongs to one dyad per record")
            membership[actor_id] = dyad["dyad_id"]
        require(sorted(actors[a]["role"] for a in dyad["actor_ids"]) == ["producer", "reviewer"],
                "A dyad must contain one producer and one reviewer")

    def check_refs(refs):
        require(all(r in sources for r in refs), "Unknown evidence source reference")

    if evidence_root is not None:
        base = Path(evidence_root).resolve()
        for source in sources.values():
            path = (base / source["relative_path"]).resolve()
            require(path.is_relative_to(base), "Evidence path escapes evidence root")
            require(path.is_file(), f"Missing evidence file: {source['relative_path']}")
            require(hashlib.sha256(path.read_bytes()).hexdigest() == source["sha256"],
                    f"Evidence hash mismatch: {source['source_id']}")

    windows = defaultdict(list)
    for task in tasks.values():
        require(task["dyad_id"] in dyads, "Unknown task dyad")
        require(task["deadline_ms"] > task["start_ms"], "Task window must have positive duration")
        if task["closure_ms"] is not None:
            require(task["closure_ms"] >= task["start_ms"], "Closure precedes task start")
        end = min(task["closure_ms"] if task["closure_ms"] is not None else task["deadline_ms"],
                  task["deadline_ms"])
        task["_effective_end"] = end
        windows[task["dyad_id"]].append((task["start_ms"], task["deadline_ms"]))
        check_refs(task["terminal_evidence_refs"])
        if task["quality_pass"] is not None:
            require(task["quality_evidence_ref"] in sources, "Graded quality requires evidence")
        if task["quality_evidence_ref"] is not None:
            check_refs([task["quality_evidence_ref"]])
    for spans in windows.values():
        ordered = sorted(spans)
        require(all(a[1] <= b[0] for a, b in zip(ordered, ordered[1:])),
                "This sequential-task protocol forbids overlapping dyad task windows")

    for version in versions.values():
        require(version["task_id"] in tasks, "Unknown version task")
        require(version["sha256"] in {s["sha256"] for s in sources.values()},
                "Version artifact hash has no declared evidence source")
        for parent_id in version["parent_ids"]:
            require(parent_id in versions and parent_id != version["version_id"], "Invalid version parent")
            require(versions[parent_id]["task_id"] == version["task_id"], "Version parent belongs to another task")
        ref = version["aic_reference"]
        if ref:
            require(ref["version_id"] is not None or ref["use_id"] is not None, "Empty AIC pointer")
            require(ref["document_sha256"] in aic_documents, "Referenced AIC document was not supplied")
            doc = aic_documents[ref["document_sha256"]]
            if ref["version_id"] is not None:
                require(ref["version_id"] in {x["id"] for x in doc["versions"]}, "Unknown existing AIC version ID")
            if ref["use_id"] is not None:
                require(ref["use_id"] in {x["id"] for x in doc["uses"]}, "Unknown existing AIC use ID")
    visiting, visited = set(), set()

    def visit_version(version_id):
        require(version_id not in visiting, "Version ancestry contains a cycle")
        if version_id in visited:
            return
        visiting.add(version_id)
        for parent_id in versions[version_id]["parent_ids"]:
            visit_version(parent_id)
        visiting.remove(version_id)
        visited.add(version_id)
    for version_id in versions:
        visit_version(version_id)

    for decision in decisions.values():
        require(decision["task_id"] in tasks, "Unknown acceptance task")
        task = tasks[decision["task_id"]]
        require(decision["version_id"] in versions and
                versions[decision["version_id"]]["task_id"] == task["task_id"], "Acceptance version/task mismatch")
        require(decision["reviewer_id"] in dyads[task["dyad_id"]]["actor_ids"] and
                actors[decision["reviewer_id"]]["role"] == "reviewer", "Acceptance requires the assigned reviewer")
        require(decision["at_ms"] >= task["start_ms"], "Acceptance precedes task start")
        check_refs(decision["evidence_refs"])

    by_actor = defaultdict(list)
    totals = {d: {"D": 0, "L": 0, "U": 0, "availability": 0, "research": 0,
                  "post_window": 0, "unallocated": 0, "stage": defaultdict(int),
                  "role": defaultdict(int)} for d in dyads}
    for interval in intervals.values():
        a, d = interval["actor_id"], interval["dyad_id"]
        require(a in actors and d in dyads, "Unknown interval actor/dyad")
        require(interval["end_ms"] > interval["start_ms"], "Interval duration must be positive")
        if interval["scope"] != "research":
            require(a in dyads[d]["actor_ids"], "Operational interval actor is outside dyad")
        by_actor[a].append((interval["start_ms"], interval["end_ms"], interval["interval_id"]))
        duration = interval["end_ms"] - interval["start_ms"]
        allocations = interval["allocations"]
        if interval["allocation_status"] == "task_resolved":
            require(bool(allocations), "Resolved allocation cannot be empty")
            require(len({x["task_id"] for x in allocations}) == len(allocations), "Duplicate task allocation")
            require(sum(x["allocated_ms"] for x in allocations) == duration, "Allocated time does not conserve interval")
        else:
            require(not allocations, "Unresolved dyad interval cannot claim task allocations")
        if len(allocations) > 1:
            require(bool(interval.get("allocation_basis")), "Shared task allocation requires a documented basis")
        for allocation in allocations:
            require(allocation["task_id"] in tasks, "Unknown allocated task")
            task = tasks[allocation["task_id"]]
            require(task["dyad_id"] == d, "Allocation crosses dyads/arms")
            if interval["scope"] == "operational":
                require(interval["end_ms"] <= task["_effective_end"], "Split operational interval at task window/closure")
                if len(allocations) == 1:
                    require(task["start_ms"] <= interval["start_ms"], "Single-task work precedes task start")
            if interval["scope"] == "post_window_operational":
                require(interval["start_ms"] >= task["deadline_ms"], "Post-window work starts before deadline")
        for version_id in interval["version_ids"]:
            require(version_id in versions and tasks[versions[version_id]["task_id"]]["dyad_id"] == d,
                    "Unknown or cross-dyad interval version")
        check_refs(interval["evidence_refs"])
        if record["record_kind"] == "human_observation":
            require(bool(interval["evidence_refs"]), "Human timing interval requires source evidence")
        if interval["scope"] == "operational":
            spans = [(t["start_ms"], t["_effective_end"]) for t in tasks.values() if t["dyad_id"] == d]
            require(not uncovered(interval["start_ms"], interval["end_ms"], spans),
                    "Operational work falls outside dyad task windows")
        active = interval["effort_state"] in ACTIVE
        if not active:
            require(interval["stage"] is None, "Inactive time must have null activity stage")
        elif interval["scope"] in {"operational", "post_window_operational"}:
            require(interval["stage"] is not None, "Active work needs a stage or U")
        x = totals[d]
        if interval["scope"] == "operational" and active:
            require(interval["stage"] is not None, "Active operational work needs a stage or U")
            x["L"] += duration
            x["D"] += duration if interval["stage"] == "D" else 0
            x["U"] += duration if interval["stage"] == "U" else 0
            x["stage"][interval["stage"]] += duration
            x["role"][actors[a]["role"]] += duration
            if interval["allocation_status"] == "dyad_unresolved":
                x["unallocated"] += duration
        elif interval["scope"] == "operational" and interval["effort_state"] == "required_availability":
            x["availability"] += duration
        elif interval["scope"] == "research" and active:
            x["research"] += duration
        elif interval["scope"] == "post_window_operational" and active:
            x["post_window"] += duration
    for a, spans in by_actor.items():
        ordered = sorted(spans)
        require(all(x[1] <= y[0] for x, y in zip(ordered, ordered[1:])),
                f"Overlapping worker intervals across roles/tasks: {a}")

    explicit_gaps = defaultdict(list)
    for gap in record["capture_gaps"]:
        require(gap["dyad_id"] in dyads and gap["actor_id"] in dyads[gap["dyad_id"]]["actor_ids"],
                "Capture gap actor/dyad mismatch")
        require(all(t in tasks and tasks[t]["dyad_id"] == gap["dyad_id"] for t in gap["task_ids"]),
                "Capture gap task mismatch")
        require((gap["start_ms"] is None) == (gap["end_ms"] is None), "Gap endpoints must both be known or unknown")
        if gap["start_ms"] is not None:
            require(gap["end_ms"] > gap["start_ms"], "Gap duration must be positive")
        explicit_gaps[gap["dyad_id"]].append(gap)
    for latency in record["latencies"]:
        require(latency["task_id"] in tasks and latency["end_ms"] > latency["start_ms"], "Invalid actorless latency")

    task_outcomes, inferred_gaps = [], defaultdict(list)
    for task in tasks.values():
        if task["final_version_id"] is not None:
            require(task["final_version_id"] in versions and
                    versions[task["final_version_id"]]["task_id"] == task["task_id"], "Final version mismatch")
        dec = None
        if task["final_decision_id"] is not None:
            require(task["final_decision_id"] in decisions, "Unknown final decision")
            dec = decisions[task["final_decision_id"]]
            require(dec["task_id"] == task["task_id"] and dec["version_id"] == task["final_version_id"],
                    "Final acceptance decision/version mismatch")
            require(all(other["at_ms"] <= dec["at_ms"] for other in decisions.values()
                        if other["task_id"] == task["task_id"]),
                    "Final decision precedes another recorded task decision")
            if task["closure_ms"] is not None:
                require(dec["at_ms"] <= task["closure_ms"], "Final decision follows declared closure")
        if task["terminal_status"] == "accepted":
            require(dec is not None and task["final_version_id"] is not None and task["closure_ms"] is not None,
                    "Claimed acceptance lacks a final decision, version or closure")
        accepted = bool(task["terminal_status"] == "accepted" and dec and
                        dec["decision"] == "accept" and dec["criteria_pass"] and
                        dec["required_closeout_complete"] and task["closure_ms"] is not None and
                        dec["at_ms"] <= task["deadline_ms"] and task["closure_ms"] <= task["deadline_ms"])
        task_outcomes.append({"task_id": task["task_id"], "dyad_id": task["dyad_id"],
                              "contribution_id": task["contribution_id"],
                              "A": int(accepted), "quality_pass": task["quality_pass"],
                              "final_version_id": task["final_version_id"]})
        for actor_id in dyads[task["dyad_id"]]["actor_ids"]:
            spans = [(a, b) for a, b, _ in by_actor[actor_id]]
            for start, end in uncovered(task["start_ms"], task["_effective_end"], spans):
                inferred_gaps[task["dyad_id"]].append({"task_id": task["task_id"], "actor_id": actor_id,
                                                      "start_ms": start, "end_ms": end})

    summaries = []
    for dyad_id, dyad in dyads.items():
        x = totals[dyad_id]
        unit_tasks = [t for t in tasks.values() if t["dyad_id"] == dyad_id]
        require(bool(unit_tasks), "Dyad has no assigned tasks")
        complete = (all(t["capture_complete"] for t in unit_tasks) and
                    not inferred_gaps[dyad_id] and not explicit_gaps[dyad_id])
        outcomes = [t for t in task_outcomes if t["dyad_id"] == dyad_id]
        Y = sum(t["A"] for t in outcomes)
        qknown = all(t["quality_pass"] is not None for t in outcomes if t["A"])
        capacity = sum(t["deadline_ms"] - t["start_ms"] for t in unit_tasks) * len(dyad["actor_ids"])
        require(x["L"] + x["availability"] <= capacity, "Observed labor exceeds task-person capacity")
        summaries.append({"dyad_id": dyad_id, "arm": dyad["arm"], "Y": Y,
                          "Y_quality": sum(t["A"] * bool(t["quality_pass"]) for t in outcomes) if qknown else None,
                          "D_ms": x["D"] if complete else None, "L_ms": x["L"] if complete else None,
                          "U_ms": x["U"], "availability_ms": x["availability"], "research_ms": x["research"],
                          "observed_D_ms": x["D"], "observed_L_ms": x["L"], "capacity_bound_ms": capacity,
                          "capture_complete": complete, "production_bounds_ms": [x["D"], x["D"] + x["U"]] if complete else None,
                          "stage_active_ms": dict(x["stage"]), "role_active_ms": dict(x["role"]),
                          "unallocated_active_ms": x["unallocated"], "post_window_active_ms": x["post_window"],
                          "inferred_capture_gaps": inferred_gaps[dyad_id], "declared_capture_gaps": explicit_gaps[dyad_id]})
    # Remove private scratch keys before returning, preserving the input object.
    for task in tasks.values():
        task.pop("_effective_end", None)
    return {"record_kind": record["record_kind"], "schema_version": SCHEMA_VERSION,
            "record_id": record["record_id"], "time_unit": "ms", "dyads": summaries,
            "task_outcomes": task_outcomes, "structural_validation": "passed",
            "evidence_bytes_verified": evidence_root is not None,
            "human_measurement_validation": "not established by this program"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--aic", type=Path, action="append", default=[])
    parser.add_argument("--evidence-root", type=Path)
    args = parser.parse_args()
    result = reconcile(json.loads(args.record.read_text()), args.schema, args.aic, args.evidence_root)
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
