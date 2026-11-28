"""Score the frozen Paper 14 comparison and diagnostic without editing observations."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BATCHES = {role: [f"{role}{i}" for i in range(1, count + 1)]
           for role, count in (("P", 4), ("R", 4), ("D", 2))}
BATCH_SIZE = 6
TOLERANCE = Fraction(5, 1000)
FIELDS = {
    "queue": ("source", "net", "net_pct", "close", "change", "change_pct", "returns_rule", "trend"),
    "labor": ("accepted", "production_minutes", "all_minutes", "extra_minutes", "prod_rate",
              "full_rate", "boundary_effect", "source"),
}
MISSING = object()
INVALID = object()
NS_PER_SECOND = 1_000_000_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def decode(raw, *, observation=False):
    def pairs(items):
        mapping = {}
        for key, value in items:
            if key in mapping:
                require(observation, f"Duplicate key in evidence metadata: {key}")
                value = INVALID
            mapping[key] = value
        return mapping

    def invalid_constant(value):
        raise ValueError(f"Invalid JSON numeric constant: {value}")

    return json.loads(raw.decode("utf-8"), parse_float=Decimal, parse_constant=invalid_constant,
                      object_pairs_hook=pairs)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def numeric(value):
    return type(value) in (int, Decimal)


def correct(value, reference):
    if numeric(reference):
        return numeric(value) and abs(Fraction(value) - Fraction(reference)) <= TOLERANCE
    return type(value) is str and value == reference


def same_value(left, right):
    """Compare JSON values for edits, with numeric equality distinct from Boolean equality."""
    if numeric(left) and numeric(right):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_value(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(same_value(a, b) for a, b in zip(left, right))
    return left == right


def utc(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(parsed),
            f"Timestamp must be UTC: {value}")
    return parsed


def read_freeze(root):
    raw = (root / "FREEZE.json").read_bytes()
    freeze = decode(raw)
    expected = {
        "PROTOCOL.md", "private/assignment.json", "private/cases.json", "private/challenges.json",
        "private/keys.json", "private/rules.json", "scripts/design.py", "scripts/io.py",
        "scripts/make_reviews.py",
    } | {f"packets/{batch}.json" for role in ("P", "D") for batch in BATCHES[role]}
    require(set(freeze["files"]) == expected, "Unexpected prefreeze manifest scope")
    files = {}
    for path, digest in freeze["files"].items():
        data = (root / path).read_bytes()
        require(sha256(data) == digest, f"Prefreeze SHA-256 mismatch: {path}")
        files[path] = data
    return freeze, sha256(raw), files


def read_receipt(path, raw):
    if not path.exists():
        return None
    require(raw is not None, f"Evidence missing for existing receipt: {path.name}")
    receipt = decode(path.read_bytes())
    require(receipt["sha256"] == sha256(raw), f"SHA-256 mismatch: {path.name}")
    require(type(receipt["bytes"]) is int and receipt["bytes"] == len(raw),
            f"Byte count mismatch: {path.name}")
    parsed = utc(receipt["utc"])
    ns = receipt["clock_ns"]
    require(type(ns) is int, f"Invalid nanosecond clock: {path.name}")
    elapsed = parsed - datetime(1970, 1, 1, tzinfo=timezone.utc)
    formatted_ns = (elapsed.days * 86400 + elapsed.seconds) * NS_PER_SECOND + elapsed.microseconds * 1000
    # io.py samples two UTC clocks in sequence. The integer clock retains nanoseconds.
    require(abs(ns - formatted_ns) <= 1_000_000_000, f"UTC clocks disagree: {path.name}")
    return receipt


def index_observations(raw, expected_ids):
    empty = {"malformed_rows": 0, "unknown_case_rows": 0, "duplicate_case_rows": 0,
             "duplicate_case_ids": [], "observed_case_rows": 0}
    if raw is None:
        return {}, {"response_status": "missing", **empty}
    try:
        rows = decode(raw, observation=True)
    except (UnicodeError, ValueError):
        rows = None
    if not isinstance(rows, list):
        return {}, {"response_status": "malformed", **empty}
    candidates = {}
    counts = Counter()
    for row in rows:
        if not isinstance(row, dict) or type(row.get("case_id")) is not str:
            counts["malformed_rows"] += 1
            continue
        case_id = row["case_id"]
        if case_id not in expected_ids:
            counts["unknown_case_rows"] += 1
            continue
        candidates.setdefault(case_id, []).append(row)
    counts["duplicate_case_rows"] = sum(len(group) - 1 for group in candidates.values())
    records = {case_id: group[0] for case_id, group in candidates.items() if len(group) == 1}
    status = "sealed" if len(records) == len(expected_ids) else "incomplete"
    return records, {"response_status": status, **{key: counts[key] for key in (
        "malformed_rows", "unknown_case_rows", "duplicate_case_rows")},
        "duplicate_case_ids": sorted(case_id for case_id, group in candidates.items() if len(group) > 1),
        "observed_case_rows": len(records)}


def read_batch(root, batch, assignment, prefreeze):
    packet_path = f"packets/{batch}.json"
    return_path = root / "returns" / f"{batch}.json"
    packet = prefreeze.get(packet_path)
    if packet is None and (root / packet_path).exists():
        packet = (root / packet_path).read_bytes()
    raw = return_path.read_bytes() if return_path.exists() else None
    opened = read_receipt(root / "receipts" / f"{batch}_open.json", packet)
    sealed = read_receipt(root / "receipts" / f"{batch}_seal.json", raw)
    require(raw is None or sealed is not None, f"Response exists without a seal: {batch}")
    require(sealed is None or opened is not None, f"Seal exists without a packet receipt: {batch}")
    duration = None
    if sealed:
        duration = sealed["clock_ns"] - opened["clock_ns"]
        require(duration > 0 and utc(sealed["utc"]) >= utc(opened["utc"]),
                f"Response time precedes packet opening: {batch}")
    observations, response_audit = index_observations(raw, assignment)
    metrics = {
        "assigned_cases": assignment,
        "open": opened,
        "seal": sealed,
        "duration_ns": duration,
        "duration_seconds": duration / NS_PER_SECOND if duration is not None else None,
        "input_bytes": opened["bytes"] if opened else None,
        "output_bytes": sealed["bytes"] if sealed else None,
        "missing_or_unusable_case_ids": [case_id for case_id in assignment if case_id not in observations],
        **response_audit,
    }
    return decode(packet) if packet is not None else None, observations, metrics


def validate_design(assignment, cases, keys, challenges):
    require(set(assignment) == {batch for group in BATCHES.values() for batch in group},
            "Frozen assignment has unexpected batches")
    require(set(cases) == set(keys) and len(cases) == 36, "Unexpected frozen case/key population")
    for batch, ids in assignment.items():
        require(len(ids) == BATCH_SIZE and len(set(ids)) == BATCH_SIZE and set(ids) <= set(cases),
                f"Unexpected assignment size or repeated case: {batch}")
        if batch[0] != "D":
            require(Counter(cases[k]["type"] for k in ids) == {"queue": 3, "labor": 3},
                    f"Assignment is out of balance: {batch}")
    branches = {role: {case_id: batch for batch in group for case_id in assignment[batch]}
                for role, group in BATCHES.items()}
    primary_ids = set(branches["P"])
    diagnostic_ids = set(branches["D"])
    require(len(primary_ids) == 24 and set(branches["R"]) == primary_ids, "Invalid paired assignment")
    require(len(diagnostic_ids) == 12 and diagnostic_ids == set(challenges)
            and not primary_ids & diagnostic_ids and primary_ids | diagnostic_ids == set(cases),
            "Invalid diagnostic assignment")
    require(Counter(cases[k]["type"] for k in diagnostic_ids) == {"queue": 6, "labor": 6},
            "The diagnostic case families are out of balance")
    for case_id, case in cases.items():
        reference = keys[case_id]
        require(case["case_id"] == case_id and set(reference) == set(FIELDS[case["type"]]),
                f"Unexpected frozen fields: {case_id}")
        for field, value in reference.items():
            require(numeric(value) or type(value) is str, f"Invalid reference value: {case_id}.{field}")
    seeded_count = 0
    for case_id, record in challenges.items():
        seeded_field = record["seeded_field"]
        reference = keys[case_id]
        require(set(record["original"]) == set(reference), f"Unexpected diagnostic fields: {case_id}")
        wrong = {field for field, value in reference.items() if not correct(record["original"][field], value)}
        require(wrong == ({seeded_field} if seeded_field else set()), f"Invalid diagnostic seed: {case_id}")
        seeded_count += seeded_field is not None
    require(seeded_count == 8, "Expected eight seeded cases and four clean controls")
    return branches


def check_packets(packets, assignment, cases, rules, challenges, originals):
    review_directions = packets["D1"]["directions"]
    for batch, packet in packets.items():
        if packet is None:
            continue
        role = batch[0]
        require(set(packet) == set(rules) | {"cases"}, f"Unexpected packet metadata: {batch}")
        require(packet["directions"] == (rules["directions"] if role == "P" else review_directions),
                f"Packet directions differ: {batch}")
        require(all(packet[field] == rules[field] for field in ("queue_rule", "labor_rule")),
                f"Packet has different case rules: {batch}")
        packet_cases = packet["cases"]
        require(len(packet_cases) == BATCH_SIZE, f"Unexpected packet case count: {batch}")
        for case_id, packet_case in zip(assignment[batch], packet_cases):
            source = packet_case if role == "P" else packet_case["case"]
            require(same_value(source, cases[case_id]), f"Packet case differs from assignment: {batch}/{case_id}")
            if role != "P":
                require(set(packet_case) == {"case", "candidate"}, f"Unexpected case metadata: {batch}/{case_id}")
                candidate = challenges[case_id]["original"] if role == "D" else originals.get(case_id)
                require(candidate is not None and same_value(packet_case["candidate"], candidate),
                        f"Packet candidate differs from sealed source: {batch}/{case_id}")


def score_case(case_id, family, reference, original, review, original_batch, review_batch, *, diagnostic=False,
               seeded_field=None):
    original_present = original is not None
    review_present = review is not None
    original = original if original_present else {}
    review = review if review_present else {}
    answer = review.get("answer", MISSING)
    answer_valid = isinstance(answer, dict)
    answer = answer if answer_valid else {}
    fields = FIELDS[family]
    original_wrong = {field for field in fields if not correct(original.get(field, MISSING), reference[field])}
    final_wrong = {field for field in fields if not correct(answer.get(field, MISSING), reference[field])}
    comparable = original_present and answer_valid
    changed = {field for field in fields
               if not same_value(original.get(field, MISSING), answer.get(field, MISSING))} if comparable else set()
    flagged = review.get("flagged_fields", MISSING)
    flags_valid = isinstance(flagged, list)
    flagged = flagged if flags_valid else []
    valid_flags = [flag for flag in flagged if type(flag) is str and flag in fields]
    flag_set = set(valid_flags)
    decision = review.get("decision", MISSING)
    expected_decision = "revise" if original_wrong else "accept"
    original_pass = len(original_wrong) == 0
    final_pass = len(final_wrong) == 0

    return {
        "case_id": case_id,
        "study": "diagnostic" if diagnostic else "primary",
        "case_family": family,
        "original_batch": original_batch,
        "review_batch": review_batch,
        "seeded_field": seeded_field,
        "original_row_present": original_present,
        "review_row_present": review_present,
        "review_answer_is_object": answer_valid,
        "field_changes_observable": comparable,
        "original_fully_correct": original_pass,
        "reviewed_fully_correct": final_pass,
        "original_fields_correct": len(fields) - len(original_wrong),
        "reviewed_fields_correct": len(fields) - len(final_wrong),
        "original_wrong_fields": sorted(original_wrong),
        "reviewed_wrong_fields": sorted(final_wrong),
        "changed_fields": sorted(changed),
        "corrected_fields": sorted(original_wrong - final_wrong) if comparable else [],
        "spoiled_fields": sorted(final_wrong - original_wrong) if comparable else [],
        "flagged_fields": sorted(flag_set),
        "correct_error_flags": sorted(flag_set & original_wrong),
        "missed_error_flags": sorted(original_wrong - flag_set),
        "false_positive_flags": sorted(flag_set - original_wrong),
        "flagged_without_change": sorted(flag_set - changed),
        "changed_without_flag": sorted(changed - flag_set),
        "flags_are_array": flags_valid,
        "unknown_or_invalid_flag_count": len(flagged) - len(valid_flags),
        "duplicate_flag_count": len(valid_flags) - len(flag_set),
        "review_decision": decision if type(decision) is str else None,
        "expected_review_decision": expected_decision,
        "valid_review_decision": type(decision) is str and decision in {"accept", "revise"},
        "decision_matches_original_state": decision == expected_decision,
        "reference": reference,
        "original_answer": original,
        "reviewed_answer": answer,
        "original_unexpected_fields": sorted(original.keys() - set(fields)),
        "reviewed_unexpected_fields": sorted(answer.keys() - set(fields)),
    }


def flag_metrics(records):
    totals = {field: sum(len(row[field]) for row in records) for field in (
        "original_wrong_fields", "reviewed_wrong_fields", "corrected_fields", "spoiled_fields",
        "flagged_fields", "correct_error_flags", "missed_error_flags", "false_positive_flags",
        "changed_fields", "flagged_without_change", "changed_without_flag")}
    totals.update({
        "tasks_with_comparable_endpoints": sum(row["field_changes_observable"] for row in records),
        "revised_tasks_with_field_changes": sum(bool(row["changed_fields"]) for row in records),
        "tasks_with_flagged_without_change": sum(bool(row["flagged_without_change"]) for row in records),
        "tasks_with_changed_without_flag": sum(bool(row["changed_without_flag"]) for row in records),
        "review_decisions_accept": sum(row["review_decision"] == "accept" for row in records),
        "review_decisions_revise": sum(row["review_decision"] == "revise" for row in records),
        "invalid_or_missing_review_decisions": sum(not row["valid_review_decision"] for row in records),
        "decision_disagreements_vs_original": sum(not row["decision_matches_original_state"] for row in records),
        "valid_decision_disagreements_vs_original": sum(row["valid_review_decision"]
                                                        and not row["decision_matches_original_state"] for row in records),
        "accepted_but_final_incorrect": sum(row["review_decision"] == "accept"
                                           and not row["reviewed_fully_correct"] for row in records),
        "unknown_or_invalid_flag_count": sum(row["unknown_or_invalid_flag_count"] for row in records),
        "duplicate_flag_count": sum(row["duplicate_flag_count"] for row in records),
    })
    return totals


def workload(batch_ids, metrics, successes=None):
    calls = [metrics[batch] for batch in batch_ids]
    observed_ns = sum(call["duration_ns"] or 0 for call in calls)
    seconds = observed_ns / NS_PER_SECOND
    complete_timing = all(call["duration_ns"] is not None for call in calls)
    result = {
        "batch_size": BATCH_SIZE,
        "planned_invocations": len(batch_ids),
        "opened_invocations": sum(call["open"] is not None for call in calls),
        "sealed_invocations": sum(call["seal"] is not None for call in calls),
        "missing_or_failed_invocations": [batch for batch in batch_ids
                                         if metrics[batch]["response_status"] != "sealed"],
        "timed_invocations": sum(call["duration_ns"] is not None for call in calls),
        "observed_input_bytes": sum(call["input_bytes"] or 0 for call in calls),
        "observed_output_bytes": sum(call["output_bytes"] or 0 for call in calls),
        "observed_packet_to_response_seconds": seconds,
        "summed_packet_to_response_seconds": seconds if complete_timing else None,
        "summed_packet_to_response_hours": seconds / 3600 if complete_timing else None,
    }
    if successes is not None:
        result.update({
            "fully_correct_tasks": successes,
            "fully_correct_per_planned_invocation": successes / len(batch_ids),
            "fully_correct_per_summed_packet_to_response_hour": successes * 3600 / seconds
            if complete_timing and seconds else None,
            "summed_packet_to_response_seconds_per_fully_correct": seconds / successes
            if complete_timing and successes else None,
        })
    return result


def csv_json(value):
    """Serialize Decimal as a JSON number and invalid duplicate members as metadata."""
    if isinstance(value, Decimal):
        return str(value)
    if value is INVALID:
        return '{"_invalid":"duplicate_key"}'
    if isinstance(value, list):
        return "[" + ",".join(csv_json(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(key) + ":" + csv_json(item) for key, item in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)


def analyse(root):
    freeze, freeze_digest, prefreeze = read_freeze(root)
    read_frozen = lambda filename: decode(prefreeze[f"private/{filename}.json"])
    assignment = read_frozen("assignment")
    cases = read_frozen("cases")
    keys = read_frozen("keys")
    challenges = read_frozen("challenges")
    rules = read_frozen("rules")
    branches = validate_design(assignment, cases, keys, challenges)

    packets, observations, metrics = {}, {}, {}
    for role in BATCHES.values():
        for batch in role:
            packets[batch], observations[batch], metrics[batch] = read_batch(root, batch, assignment[batch], prefreeze)
    first_open = min((utc(call["open"]["utc"]) for call in metrics.values() if call["open"]), default=None)
    require(first_open is None or utc(freeze["utc"]) < first_open, "Packet opened before the frozen design")
    originals = {case_id: {key: value for key, value in row.items() if key != "case_id"}
                 for batch in BATCHES["P"] for case_id, row in observations[batch].items()}
    check_packets(packets, assignment, cases, rules, challenges, originals)
    for case_id, reviewer in branches["R"].items():
        producer = branches["P"][case_id]
        opened, sealed = metrics[reviewer]["open"], metrics[producer]["seal"]
        require(opened is None or (sealed is not None and sealed["clock_ns"] <= opened["clock_ns"]),
                f"Review packet opened before the original sealed: {case_id}")

    primary = [score_case(case_id, cases[case_id]["type"], keys[case_id], originals.get(case_id),
                          observations[branches["R"][case_id]].get(case_id), branches["P"][case_id],
                          branches["R"][case_id]) for case_id in sorted(branches["P"])]
    diagnostic = [score_case(case_id, cases[case_id]["type"], keys[case_id], challenges[case_id]["original"],
                             observations[branches["D"][case_id]].get(case_id), None, branches["D"][case_id],
                             diagnostic=True, seeded_field=challenges[case_id]["seeded_field"])
                  for case_id in sorted(branches["D"])]
    producer_correct = sum(row["original_fully_correct"] for row in primary)
    reviewed_correct = sum(row["reviewed_fully_correct"] for row in primary)
    paired = Counter((row["original_fully_correct"], row["reviewed_fully_correct"]) for row in primary)
    seeded = [row for row in diagnostic if row["seeded_field"] is not None]
    controls = [row for row in diagnostic if row["seeded_field"] is None]
    summary = {
        "integrity": {"freeze_utc": freeze["utc"], "freeze_sha256": freeze_digest,
                      "verified_prefreeze_files": len(prefreeze),
                      "verified_packet_receipts": sum(call["open"] is not None for call in metrics.values()),
                      "verified_response_receipts": sum(call["seal"] is not None for call in metrics.values()),
                      "verified_primary_review_candidates": sum(len(assignment[batch]) for batch in BATCHES["R"]
                                                                if packets[batch] is not None),
                      "first_packet_open_utc": first_open.isoformat() if first_open is not None else None},
        "scoring": {"fields_per_case": 8, "numeric_absolute_tolerance": 0.005,
                    "numeric_strings_and_booleans_allowed": False,
                    "model": "GPT-6.2-Sol", "reasoning": "medium"},
        "duration_source": "Seal minus open UTC clock_ns, summed across assigned invocations",
        "primary": {
            "paired_cases": len(primary),
            "fields_per_workflow": len(primary) * 8,
            "producer_only_fully_correct": producer_correct,
            "reviewed_fully_correct": reviewed_correct,
            "paired_counts": {"both_pass": paired[True, True], "producer_only_pass": paired[True, False],
                              "reviewed_only_pass": paired[False, True], "neither_pass": paired[False, False]},
            "reviewed_minus_producer_percentage_points": (reviewed_correct - producer_correct) * 100 / len(primary),
            "producer_only_correct_fields": sum(row["original_fields_correct"] for row in primary),
            "reviewed_correct_fields": sum(row["reviewed_fields_correct"] for row in primary),
            "added_reviewer_invocations": len(BATCHES["R"]),
            "verification_and_revision": flag_metrics(primary),
        },
        "productivity": {
            "producer_only": workload(BATCHES["P"], metrics, producer_correct),
            "reviewed": workload(BATCHES["P"] + BATCHES["R"], metrics, reviewed_correct),
        },
        "diagnostic": {
            "seeded_cases": len(seeded),
            "clean_controls": len(controls),
            "seeded_field_detected": sum(row["seeded_field"] in row["correct_error_flags"] for row in seeded),
            "seeded_field_corrected": sum(row["seeded_field"] in row["corrected_fields"] for row in seeded),
            "seeded_cases_fully_correct_after_review": sum(row["reviewed_fully_correct"] for row in seeded),
            "clean_cases_with_false_flags": sum(bool(row["false_positive_flags"]) for row in controls),
            "false_flags_on_clean_cases": sum(len(row["false_positive_flags"]) for row in controls),
            "clean_cases_with_revise_decision": sum(row["review_decision"] == "revise" for row in controls),
            "clean_cases_fully_correct_after_review": sum(row["reviewed_fully_correct"] for row in controls),
            "introduced_errors": sum(len(row["spoiled_fields"]) for row in diagnostic),
            "cases_with_introduced_errors": sum(bool(row["spoiled_fields"]) for row in diagnostic),
            "verification_and_revision": flag_metrics(diagnostic),
            "workload": workload(BATCHES["D"], metrics),
        },
        "batches": metrics,
    }
    return summary, primary + diagnostic


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="experiment containing the frozen inputs")
    parser.add_argument("--output", type=Path, help="results directory, default ROOT/results")
    args = parser.parse_args()
    summary, rows = analyse(args.root)
    output = args.output or args.root / "results"
    output.mkdir(parents=True, exist_ok=True)
    with (output / "endpoints.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: csv_json(value) if isinstance(value, (dict, list)) else value
                             for key, value in row.items()})
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
