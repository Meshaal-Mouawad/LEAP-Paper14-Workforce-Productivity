#!/usr/bin/env python3
"""Constructed integrity checks. These are not human productivity observations."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from reconcile_worklog import RecordError, reconcile

ROOT = Path(__file__).resolve().parents[1]


def interval(identity, actor, start, end, stage=None, state="active", scope="operational", task="T1"):
    return {"interval_id": identity, "actor_id": actor, "dyad_id": "D1", "start_ms": start * 1000,
            "end_ms": end * 1000, "scope": scope, "effort_state": state, "stage": stage,
            "allocation_status": "task_resolved", "allocations": [{"task_id": task, "allocated_ms": (end-start)*1000}],
            "version_ids": ["V1"] if task == "T1" else [], "evidence_refs": ["E1"]}


def base_record():
    evidence = b"Constructed worklog fixture. No human observations.\n"
    artifact = b"Constructed accepted task output.\n"
    return {"schema_version": "P14-WORK/0.1", "record_kind": "constructed_test", "record_id": "F01", "time_unit": "ms",
            "actors": [{"actor_id": "P1", "role": "producer"}, {"actor_id": "R1", "role": "reviewer"}],
            "dyads": [{"dyad_id": "D1", "arm": "human", "actor_ids": ["P1", "R1"]}],
            "tasks": [{"task_id": "T1", "contribution_id": "C1", "dyad_id": "D1", "family": "constructed_brief", "form_id": "CONSTRUCTED-F1",
                       "start_ms": 0, "deadline_ms": 1200000, "closure_ms": 1200000, "terminal_status": "accepted",
                       "final_version_id": "V1", "final_decision_id": "A1", "quality_pass": None,
                       "quality_evidence_ref": None, "capture_complete": True, "terminal_evidence_refs": ["E1"]}],
            "versions": [{"version_id": "V1", "task_id": "T1", "parent_ids": [],
                          "sha256": hashlib.sha256(artifact).hexdigest(), "aic_reference": None}],
            "intervals": [interval("I1", "P1", 0, 600, "D"), interval("I2", "P1", 600, 720, "V"),
                          interval("I3", "P1", 720, 900, "R"), interval("I4", "P1", 900, 960, "O"),
                          interval("I5", "P1", 960, 1200, state="off_task"),
                          interval("I6", "R1", 0, 900, state="off_task"),
                          interval("I7", "R1", 900, 1140, "V"), interval("I8", "R1", 1140, 1200, "H")],
            "acceptance_decisions": [{"decision_id": "A1", "task_id": "T1", "version_id": "V1", "reviewer_id": "R1",
                                      "at_ms": 1200000, "decision": "accept", "criteria_pass": True,
                                      "required_closeout_complete": True, "rubric_id": "CONSTRUCTED-RUBRIC",
                                      "evidence_refs": ["E1"]}],
            "capture_gaps": [], "latencies": [],
            "evidence_sources": [{"source_id": "E1", "sha256": hashlib.sha256(evidence).hexdigest(),
                                  "relative_path": "fixture_source.txt", "kind": "constructed_reference"},
                                 {"source_id": "EV1", "sha256": hashlib.sha256(artifact).hexdigest(),
                                  "relative_path": "fixture_output.txt", "kind": "constructed_artifact"}]}


def failed_extension():
    r = base_record()
    task = copy.deepcopy(r["tasks"][0])
    task.update(task_id="T2", contribution_id="C2", form_id="CONSTRUCTED-F2", start_ms=1200000, deadline_ms=1800000,
                closure_ms=1800000, terminal_status="rejected", final_version_id="V2", final_decision_id="A2")
    r["tasks"].append(task)
    version = copy.deepcopy(r["versions"][0]); version.update(version_id="V2", task_id="T2");r["versions"].append(version)
    dec = copy.deepcopy(r["acceptance_decisions"][0]);dec.update(decision_id="A2", task_id="T2", version_id="V2",
                                                              at_ms=1800000, decision="reject", criteria_pass=False)
    r["acceptance_decisions"].append(dec)
    r["intervals"] += [interval("I9", "P1", 1200, 1500, "D", task="T2"),
                       interval("I10", "P1", 1500, 1620, "V", task="T2"),
                       interval("I11", "P1", 1620, 1800, state="off_task", task="T2"),
                       interval("I12", "R1", 1200, 1620, state="off_task", task="T2"),
                       interval("I13", "R1", 1620, 1680, "V", task="T2"),
                       interval("I14", "R1", 1680, 1800, state="off_task", task="T2")]
    return r


def two_arm_record():
    r = base_record(); second = copy.deepcopy(r)
    mapping = {"D1": "D2", "P1": "P2", "R1": "R2", "T1": "T2", "C1": "C2", "V1": "V2", "A1": "A2"}
    mapping.update({f"I{i}": f"J{i}" for i in range(1, 9)})
    def remap(value):
        if isinstance(value, dict): return {k: remap(v) for k, v in value.items()}
        if isinstance(value, list): return [remap(v) for v in value]
        if isinstance(value, str): return mapping.get(value, value)
        return value
    second = remap(second);second["dyads"][0]["arm"] = "ai"
    # The AI fixture has a different D/B partition with the same total labor.
    second["intervals"][0]["stage"] = "VR"
    second["intervals"][2]["stage"] = "D"
    for key in ["actors", "dyads", "tasks", "versions", "intervals", "acceptance_decisions"]:
        r[key].extend(second[key])
    r["record_id"] = "CONSTRUCTED-TWO-ARM"
    return r


class WorklogChecks(unittest.TestCase):
    def summary(self, record): return reconcile(record)["dyads"][0]

    def test_01_exact_conservation_and_unique_output(self):
        r = base_record(); before = copy.deepcopy(r); d = self.summary(r)
        self.assertEqual((d["Y"], d["D_ms"], d["L_ms"]), (1, 600000, 1260000))
        self.assertTrue(d["capture_complete"]); self.assertEqual(r, before)
        self.assertEqual(d["capacity_bound_ms"], 2400000)
        r = failed_extension(); r["tasks"][1]["contribution_id"] = "C1"
        with self.assertRaisesRegex(RecordError, "Duplicate contribution_id"):
            reconcile(r)

    def test_02_failure_labor_retained(self):
        d = self.summary(failed_extension())
        self.assertEqual((d["Y"], d["D_ms"], d["L_ms"]), (1, 900000, 1740000))
        for status in ["timed_out", "abandoned"]:
            r = failed_extension(); r["tasks"][1].update(terminal_status=status, final_decision_id=None)
            r["acceptance_decisions"] = r["acceptance_decisions"][:1]
            self.assertEqual(self.summary(r)["L_ms"], 1740000)
            self.assertEqual(self.summary(r)["Y"], 1)

    def test_03_worker_overlap_rejected_across_stages(self):
        r = base_record(); r["intervals"].append(interval("BAD", "P1", 700, 800, "H"))
        before = copy.deepcopy(r)
        with self.assertRaisesRegex(RecordError, "Overlapping worker"):
            reconcile(r)
        self.assertEqual(r, before)

    def test_04_shared_allocation_conservation(self):
        r = failed_extension(); i = r["intervals"][0]
        i["allocations"] = [{"task_id": "T1", "allocated_ms": 450000}, {"task_id": "T2", "allocated_ms": 150000}]
        i["allocation_basis"] = "constructed documented shared preparation"
        self.assertEqual(self.summary(r)["L_ms"], 1740000)
        i["allocations"][1]["allocated_ms"] = 600000
        with self.assertRaisesRegex(RecordError, "conserve"):
            reconcile(r)

    def test_05_waiting_states_and_actorless_latency(self):
        r = base_record();r["intervals"][4]["effort_state"] = "required_availability"
        r["latencies"] = [{"latency_id": "LAT1", "task_id": "T1", "start_ms": 0, "end_ms": 120000, "kind": "model_execution"}]
        d = self.summary(r);self.assertEqual((d["L_ms"], d["availability_ms"]), (1260000, 240000))
        r["intervals"][4].update(effort_state="unattended_wait", stage=None)
        self.assertEqual(self.summary(r)["L_ms"], 1260000)
        r["intervals"][4].update(effort_state="attended_wait", stage="V")
        self.assertEqual(self.summary(r)["L_ms"], 1500000)

    def test_06_mixed_vr_counted_once(self):
        r = base_record();r["intervals"][2]["stage"] = "VR";d = self.summary(r)
        self.assertEqual(d["L_ms"], 1260000); self.assertEqual(d["stage_active_ms"]["VR"], 180000)

    def test_07_timely_acceptance_closeout_and_duplicates(self):
        r = base_record();r["tasks"][0]["closure_ms"] = 1300000;r["acceptance_decisions"][0]["at_ms"] = 1300000
        self.assertEqual(self.summary(r)["Y"], 0)
        r = base_record();r["acceptance_decisions"][0]["required_closeout_complete"] = False
        self.assertEqual(self.summary(r)["Y"], 0)
        r = base_record();v = copy.deepcopy(r["versions"][0]);v.update(version_id="V0");r["versions"].append(v)
        a = copy.deepcopy(r["acceptance_decisions"][0]);a.update(decision_id="A0",version_id="V0",at_ms=1000000)
        r["acceptance_decisions"].append(a)
        self.assertEqual(self.summary(r)["Y"], 1)

    def test_08_source_support_never_becomes_acceptance(self):
        r = base_record();r["tasks"][0].update(terminal_status="timed_out", final_decision_id=None)
        r["acceptance_decisions"] = []
        self.assertEqual(self.summary(r)["Y"], 0)
        r["tasks"][0]["terminal_status"] = "accepted"
        with self.assertRaisesRegex(RecordError, "Claimed acceptance"):
            reconcile(r)

    def test_09_research_time_is_separate(self):
        r = base_record();r["intervals"][4].update(scope="research", effort_state="active", stage=None)
        d = self.summary(r);self.assertEqual((d["L_ms"],d["research_ms"]),(1260000,240000))

    def test_10_representation_equality(self):
        from export_audit_views import make_views, normalize
        r = base_record();a,b,receipt = make_views(r)
        self.assertEqual(normalize(a), normalize(b));self.assertTrue(receipt["normalization_equal"])
        self.assertEqual(reconcile(normalize(a)),reconcile(normalize(b)))

    def test_11_unclassified_known_time_and_missing_physical_time(self):
        r = base_record();r["intervals"][2]["stage"] = "U";d = self.summary(r)
        self.assertEqual((d["L_ms"],d["U_ms"],d["production_bounds_ms"]),(1260000,180000,[600000,780000]))
        r = base_record();del r["intervals"][2];d = self.summary(r)
        self.assertFalse(d["capture_complete"]);self.assertIsNone(d["L_ms"]);self.assertIsNone(d["D_ms"])
        self.assertEqual(d["observed_L_ms"],1080000);self.assertTrue(d["inferred_capture_gaps"])

    def test_12_boundary_split_and_unallocated_pool(self):
        r = base_record();r["intervals"][-1]["end_ms"] = 1300000
        r["intervals"][-1]["allocations"][0]["allocated_ms"] = 160000
        with self.assertRaisesRegex(RecordError, "Split operational"):
            reconcile(r)
        r = base_record();r["intervals"][0].update(allocation_status="dyad_unresolved",allocations=[])
        d=self.summary(r);self.assertEqual((d["L_ms"],d["unallocated_active_ms"]),(1260000,600000))

    def test_13_quality_unknown_false_and_true(self):
        r=base_record();self.assertIsNone(self.summary(r)["Y_quality"])
        r["tasks"][0].update(quality_pass=False,quality_evidence_ref="E1")
        self.assertEqual(self.summary(r)["Y_quality"],0)
        r["tasks"][0]["quality_pass"]=True;self.assertEqual(self.summary(r)["Y_quality"],1)

    def test_14_aic_hash_and_existing_ids(self):
        r=base_record()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"aic.json"
            path.write_text(json.dumps({"profile":"LEAP-AIC/0.2","versions":[{"id":"urn:constructed:version"}],"uses":[]}))
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            r["versions"][0]["aic_reference"]={"document_sha256":digest,"version_id":"urn:constructed:version","use_id":None}
            self.assertEqual(reconcile(r,aic_paths=[path])["dyads"][0]["Y"],1)
            r["versions"][0]["aic_reference"]["version_id"]="urn:missing"
            with self.assertRaisesRegex(RecordError,"Unknown existing AIC"):
                reconcile(r,aic_paths=[path])

    def test_15_declared_unknown_gap_and_record_schema(self):
        r=base_record();r["capture_gaps"]=[{"gap_id":"G1","actor_id":"P1","dyad_id":"D1","task_ids":["T1"],
                                          "start_ms":None,"end_ms":None,"reason":"constructed unquantified capture failure"}]
        d=self.summary(r);self.assertFalse(d["capture_complete"]);self.assertIsNone(d["L_ms"])
        r=base_record();r["time_unit"]="seconds"
        with self.assertRaisesRegex(RecordError,"Schema"):
            reconcile(r)

    def test_16_real_evidence_bytes_checked_when_requested(self):
        r=base_record();d=reconcile(r,evidence_root=ROOT/"fixtures")
        self.assertTrue(d["evidence_bytes_verified"])
        r["evidence_sources"][0]["sha256"]="0"*64
        with self.assertRaisesRegex(RecordError,"Evidence hash mismatch"):
            reconcile(r,evidence_root=ROOT/"fixtures")

    def test_17_terminal_outcome_must_be_known_and_supported(self):
        for status in ["unknown", "pending", None]:
            r = base_record(); r["tasks"][0]["terminal_status"] = status
            with self.assertRaisesRegex(RecordError, "Schema"):
                reconcile(r)
        r = base_record(); r["tasks"][0]["terminal_evidence_refs"] = []
        with self.assertRaisesRegex(RecordError, "Schema"):
            reconcile(r)
        r = base_record(); r["tasks"][0]["closure_ms"] = None
        with self.assertRaisesRegex(RecordError, "Schema"):
            reconcile(r)

    def test_18_latest_decision_and_integer_time_required(self):
        r = base_record(); other = copy.deepcopy(r["acceptance_decisions"][0])
        other.update(decision_id="A2", at_ms=1201000, decision="reject")
        r["acceptance_decisions"].append(other)
        with self.assertRaisesRegex(RecordError, "Final decision precedes"):
            reconcile(r)
        r = base_record(); r["intervals"][0]["start_ms"] = 0.0
        with self.assertRaisesRegex(RecordError, "stored as integers"):
            reconcile(r)


if __name__ == "__main__":
    unittest.main(verbosity=2)
