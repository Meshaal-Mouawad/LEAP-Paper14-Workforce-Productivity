#!/usr/bin/env python3
"""Constructed checks of Paper14 statistics; these fixtures are not study data."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import scipy
from scipy.stats import t

sys.dont_write_bytecode = True
import plan_and_analyse as stats


def dyad(ident, arm, y, d, labor, quality=None):
    return {"dyad_id": ident, "arm": arm, "Y": y,
            "Y_quality": y if quality is None else quality,
            "D_ms": d, "L_ms": labor, "U_ms": 0,
            "availability_ms": 0, "research_ms": 0,
            "capacity_bound_ms": 21_600_000, "capture_complete": True}


def work_fixture():
    return {"record_kind": "constructed_test", "schema_version": "P14-WORK/0.1", "dyads": [
        dyad("H1", "human", 1, 60_000, 120_000),
        dyad("H2", "human", 3, 180_000, 300_000),
        dyad("A1", "ai", 2, 30_000, 140_000),
        dyad("A2", "ai", 4, 90_000, 280_000),
    ]}


def pilot_fixture():
    human_d = [90, 130, 180, 220, 260, 330]
    human_l = [200, 210, 330, 370, 460, 650]
    ai_d = [40, 85, 90, 130, 160, 175]
    ai_l = [190, 260, 245, 350, 330, 480]
    rows = []
    for arm, ds, ls in (("human", human_d, human_l), ("ai", ai_d, ai_l)):
        for i, (d, labor) in enumerate(zip(ds, ls)):
            rows.append(dyad(f"{arm}{i}", arm, 1 + i % 4, d * 6000, labor * 6000))
    return {"record_kind": "constructed_test", "schema_version": "P14-WORK/0.1", "dyads": rows}


def audit_fixture(n=6, scale=1.0):
    return {"record_kind": "constructed_test", "schema_version": "P14-AUDIT/0.1",
            "assignment_design": "complete_balanced_unstratified",
            "auditors": [
                {"auditor_id": f"{arm}{i}", "arm": arm,
                 "labor_error_fraction": scale * (0.02 + (i % 6) * 0.035 + offset)}
                for arm, offset in (("conventional", 0.10), ("linked", 0.0)) for i in range(n)
            ]}


class StatisticalChecks(unittest.TestCase):
    def test_pooled_totals_identity_and_not_mean_individual_rates(self):
        result = stats.analyse_dyads(work_fixture())
        self.assertAlmostEqual(result["full"]["ratio"], 1.5)
        self.assertAlmostEqual(result["production"]["ratio"], 3.0)
        self.assertAlmostEqual(result["accounting"]["F"], 0.5)
        self.assertAlmostEqual(result["accounting"]["Delta"], -math.log(2))
        self.assertAlmostEqual(result["full"]["ratio"] / result["production"]["ratio"], result["accounting"]["F"])
        human_rate = result["full"]["arm_rates_per_person_hour"]["human"]
        self.assertAlmostEqual(human_rate, 4 / 420_000 * stats.HOUR_MS)
        wrong_mean = np.mean([1 / 120_000, 3 / 300_000]) * stats.HOUR_MS
        self.assertNotAlmostEqual(human_rate, wrong_mean)

    def test_joint_delta_variance_and_welch_interval(self):
        result = stats.analyse_dyads(work_fixture())["accounting"]
        human_u = np.array([60., 180.]) / 120 - np.array([120., 300.]) / 210
        ai_u = np.array([30., 90.]) / 60 - np.array([140., 280.]) / 210
        vh, va = np.var(human_u, ddof=1) / 2, np.var(ai_u, ddof=1) / 2
        expected_se = math.sqrt(vh + va)
        expected_df = (vh + va) ** 2 / (vh ** 2 + va ** 2)
        self.assertAlmostEqual(result["se"], expected_se)
        self.assertAlmostEqual(result["df"], expected_df)
        expected_half = t.ppf(.975, expected_df) * expected_se
        self.assertAlmostEqual(result["delta_ci95"][0], -math.log(2) - expected_half)
        # Independent full/partial variances would discard their joint covariance.
        self.assertEqual(result["method"], "joint_dyad_delta_welch")

    def test_jackknife_uses_whole_dyads(self):
        got = stats.analyse_dyads(work_fixture())["accounting"]["jackknife_sensitivity"]
        leave_h = np.log(np.array([180 / 300, 60 / 120]))
        leave_a = np.log(np.array([90 / 280, 30 / 140]))
        variance = .5 * np.sum((leave_h - leave_h.mean()) ** 2) + .5 * np.sum((leave_a - leave_a.mean()) ** 2)
        self.assertAlmostEqual(got["variance"], variance)
        self.assertEqual(got["df"], 1)
        self.assertEqual(got["method"], "whole_dyad_delete_one_jackknife")

    def test_zero_accepted_arm_keeps_accounting_factor(self):
        data = work_fixture()
        for row in data["dyads"]:
            if row["arm"] == "ai":
                row["Y"] = row["Y_quality"] = 0
        result = stats.analyse_dyads(data)
        self.assertEqual(result["full"]["status"], "zero_output_arm")
        self.assertEqual(result["full"]["arm_rates_per_person_hour"]["ai"], 0)
        self.assertEqual(result["full"]["ratio"], 0.0)
        self.assertIsNone(result["full"]["ratio_ci95"])
        self.assertLess(result["full"]["difference"], 0)
        self.assertAlmostEqual(result["accounting"]["F"], .5)
        for row in data["dyads"]:
            if row["arm"] == "human":
                row["Y"] = row["Y_quality"] = 0
        self.assertIsNone(stats.analyse_dyads(data)["full"]["ratio"])

    def test_failed_attempt_labor_changes_rate_without_output(self):
        data = work_fixture()
        before = stats.analyse_dyads(data)["full"]["arm_rates_per_person_hour"]["ai"]
        # Aggregated dyad retains an added failed attempt's time, with Y unchanged.
        data["dyads"][2]["L_ms"] += 60_000
        after = stats.analyse_dyads(data)["full"]["arm_rates_per_person_hour"]["ai"]
        self.assertLess(after, before)
        self.assertAlmostEqual(after, 6 / 480_000 * stats.HOUR_MS)

    def test_research_and_required_availability_are_separate(self):
        data = work_fixture()
        base = stats.analyse_dyads(data)
        data["dyads"][0]["research_ms"] = 50_000
        data["dyads"][0]["availability_ms"] = 100_000
        result = stats.analyse_dyads(data)
        self.assertEqual(base["full"], result["full"])
        self.assertEqual(result["research_ms"]["human"], 50_000)
        self.assertAlmostEqual(result["capacity_committed_sensitivity"]["arm_rates_per_person_hour"]["human"], 4 / 520_000 * stats.HOUR_MS)

    def test_unclassified_active_time_keeps_full_and_bounds_accounting(self):
        data = work_fixture()
        data["dyads"][0]["U_ms"] = 60_000
        result = stats.analyse_dyads(data)
        self.assertEqual(result["status"], "bounded_unclassified_active_time")
        self.assertAlmostEqual(result["full"]["ratio"], 1.5)
        self.assertIsNone(result["production"])
        self.assertIsNone(result["accounting"])
        bounds = result["identification_bounds"]
        self.assertEqual(bounds["kind"], "identification_bounds_not_sampling_CI")
        self.assertAlmostEqual(bounds["F"]["lower"], .4)
        self.assertAlmostEqual(bounds["F"]["upper"], .5)
        self.assertAlmostEqual(bounds["Delta"]["lower"], math.log(.4))
        self.assertAlmostEqual(bounds["Delta"]["upper"], math.log(.5))

    def test_missing_physical_time_preserves_dyad_and_uses_capacity_bound(self):
        data = work_fixture()
        row = data["dyads"][0]
        row.update(capture_complete=False, observed_D_ms=row["D_ms"], observed_L_ms=row["L_ms"],
                   D_ms=None, L_ms=None, capacity_bound_ms=180_000)
        result = stats.analyse_dyads(data)
        self.assertEqual(result["arm_dyads"], {"human": 2, "ai": 2})
        self.assertFalse(result["complete_case_deletion"])
        self.assertIsNone(result["full"])
        bounds = result["identification_bounds"]
        self.assertEqual(bounds["arms"]["human"]["L_ms"], [420_000, 480_000])
        self.assertAlmostEqual(bounds["arms"]["human"]["full_rate_per_person_hour"]["lower"], 30.0)
        self.assertLessEqual(bounds["F"]["lower"], .5)
        self.assertGreaterEqual(bounds["F"]["upper"], .5)
        # Known inactive availability cannot be reassigned to active missing time.
        row["availability_ms"] = 30_000
        tighter = stats.analyse_dyads(data)["identification_bounds"]
        self.assertEqual(tighter["arms"]["human"]["L_ms"], [420_000, 450_000])

    def test_quality_secondary_requires_all_accepted_outputs_graded(self):
        data = work_fixture()
        data["dyads"][2]["Y_quality"] = 1
        result = stats.analyse_dyads(data)
        self.assertAlmostEqual(result["full"]["ratio"], 1.5)
        self.assertAlmostEqual(result["quality_qualified"]["full"]["ratio"], 1.25)
        data["dyads"][2]["Y_quality"] = None
        result = stats.analyse_dyads(data)
        self.assertIsNone(result["quality_qualified"])
        self.assertFalse(result["quality_reference_complete"])
        self.assertAlmostEqual(result["full"]["ratio"], 1.5)

    def test_validation_rejects_invalid_provenance_duplicate_units_and_labor(self):
        for change in ("provenance", "duplicate", "labor", "missing_U", "false_missing", "deleted_dyad"):
            data = work_fixture()
            if change == "provenance":
                data["record_kind"] = "experimental_results"
            elif change == "duplicate":
                data["dyads"][1]["dyad_id"] = "H1"
            elif change == "labor":
                data["dyads"][0]["U_ms"] = 999_999
            elif change == "missing_U":
                del data["dyads"][0]["U_ms"]
            elif change == "false_missing":
                data["dyads"][0]["capture_complete"] = False
            else:
                data["dyads"].pop()
            with self.subTest(change=change), self.assertRaises(ValueError):
                stats.analyse_dyads(data)

    def test_precision_bootstrap_is_reproducible_and_selects_smallest_grid_value(self):
        data = pilot_fixture()
        first = stats.plan_main_from_pilot(data)
        second = stats.plan_main_from_pilot(copy.deepcopy(data))
        self.assertEqual(first, second)
        self.assertEqual(first["bootstrap_draws"], 10_000)
        self.assertEqual(first["seed"], 141126)
        self.assertEqual(first["record_kind"], "constructed_test")
        self.assertFalse(first["planning_guarantee"])
        self.assertFalse(first["uses_observed_treatment_effect"])
        total_var = sum(x["planning_variance"] for x in first["coded_arm_variances"].values())
        eligible = []
        for candidate in first["candidates"]:
            n = candidate["dyads_per_arm"]
            expected = t.ppf(.975, n - 1) * math.sqrt(total_var / n)
            self.assertAlmostEqual(candidate["projected_log_halfwidth"], expected)
            if expected <= math.log(1.10):
                eligible.append(2 * n)
        self.assertEqual(first["selected_total_dyads"], min(eligible) if eligible else None)
        self.assertEqual([c["total_dyads"] for c in first["candidates"]], list(range(32, 257, 8)))
        for row in data["dyads"]:
            row["Y"] = row["Y_quality"] = 0
        # Outcome treatment contrast does not influence the nuisance-variance plan.
        self.assertEqual(first, stats.plan_main_from_pilot(data))

    def test_precision_refuses_degenerate_unclassified_or_missing_time(self):
        data = pilot_fixture()
        for row in data["dyads"]:
            row["L_ms"] = 2 * row["D_ms"]
        self.assertEqual(stats.plan_main_from_pilot(data)["status"], "not_ready")
        data = pilot_fixture()
        data["dyads"][0]["U_ms"] = 1
        self.assertEqual(stats.plan_main_from_pilot(data)["status"], "not_ready")
        data = pilot_fixture()
        row = data["dyads"][0]
        row.update(capture_complete=False, observed_D_ms=row["D_ms"], observed_L_ms=row["L_ms"], D_ms=None, L_ms=None)
        self.assertEqual(stats.plan_main_from_pilot(data)["status"], "not_ready")

    def test_pilot_sensitivity_recomputes_5_6_bootstrap_and_flags_without_replacing_plan(self):
        data = pilot_fixture()
        original = copy.deepcopy(data)
        baseline = stats.plan_main_from_pilot(data)
        result = stats.pilot_sensitivity(data)
        self.assertEqual(data, original)
        self.assertEqual(result["record_kind"], "constructed_test")
        self.assertEqual(result["baseline_selected_total_dyads"], baseline["selected_total_dyads"])
        self.assertTrue(result["primary_plan_unchanged"])
        self.assertFalse(result["planning_guarantee"])
        self.assertEqual(len(result["deletions"]), 12)
        self.assertEqual({r["deleted_dyad_id"] for r in result["deletions"]}, {r["dyad_id"] for r in data["dyads"]})
        deleted = next(r for r in result["deletions"] if r["deleted_dyad_id"] == "human0")
        self.assertEqual(deleted["remaining_dyads"], {"human": 5, "ai": 6})
        # Independent reference calculation uses each remaining arm's actual
        # number of tuples in every bootstrap draw, not the original fixed six.
        rng = np.random.default_rng(141126)
        planning_variances = []
        for code, arm in (("A", "human"), ("B", "ai")):
            rows = sorted([r for r in data["dyads"] if r["arm"] == arm and r["dyad_id"] != "human0"], key=lambda r: r["dyad_id"])
            d = np.array([r["D_ms"] for r in rows], dtype=float)
            labor = np.array([r["L_ms"] for r in rows], dtype=float)
            u = d / d.mean() - labor / labor.mean()
            indices = rng.integers(0, len(rows), size=(10000, len(rows)))
            bd, bl = d[indices], labor[indices]
            bu = bd / bd.mean(axis=1, keepdims=True) - bl / bl.mean(axis=1, keepdims=True)
            allowance = max(np.quantile(np.var(bu, axis=1, ddof=1), .9), 1.5 * np.var(u, ddof=1))
            self.assertEqual(deleted["coded_arm_variances"][code]["pilot_dyads"], len(rows))
            self.assertAlmostEqual(deleted["coded_arm_variances"][code]["planning_variance"], allowance)
            planning_variances.append(allowance)
        eligible = [n for n in range(32, 257, 8)
                    if t.ppf(.975, n // 2 - 1) * math.sqrt(sum(planning_variances) / (n // 2)) <= math.log(1.10)]
        self.assertEqual(deleted["selected_total_dyads"], min(eligible) if eligible else None)
        self.assertIn("influence_concentration_gt_0_5:B", result["baseline_instability_flags"])
        shifted = next(r for r in result["deletions"] if r["deleted_dyad_id"] == "ai2")
        self.assertEqual(shifted["signed_main_grid_step_change"], 2)
        self.assertIn("sample_size_shift_ge_2_grid_steps", shifted["instability_flags"])
        self.assertTrue(result["requires_pilot_extension_decision"])
        self.assertEqual(stats.plan_main_from_pilot(data), baseline)
        trimmed = copy.deepcopy(data)
        trimmed["dyads"] = [r for r in trimmed["dyads"] if r["dyad_id"] != "human0"]
        with self.assertRaises(ValueError):
            stats.plan_main_from_pilot(trimmed)
        with tempfile.TemporaryDirectory(prefix="p14-sensitivity-check-") as directory:
            path = Path(directory) / "constructed_pilot.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            cli = subprocess.run([sys.executable, str(Path(stats.__file__)), "pilot-sensitivity", str(path)], capture_output=True, text=True)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            self.assertEqual(json.loads(cli.stdout), result)

    def test_precision_never_calls_ceiling_adequate_when_target_not_met(self):
        data = pilot_fixture()
        for arm in ("human", "ai"):
            rows = [r for r in data["dyads"] if r["arm"] == arm]
            for i, row in enumerate(rows):
                row["D_ms"] = 1000 if i < 5 else 1_000_000
                row["L_ms"] = 1_100_000
        result = stats.plan_main_from_pilot(data)
        self.assertEqual(result["status"], "target_not_met_within_ceiling")
        self.assertIsNone(result["selected_total_dyads"])
        self.assertFalse(any(c["meets_target"] for c in result["candidates"]))

    def test_audit_welch_uses_auditors_and_unbounded_error(self):
        data = audit_fixture(scale=10)
        result = stats.analyse_auditors(data)
        self.assertGreater(result["mean_labor_error_fraction"]["conventional"], 1)
        self.assertAlmostEqual(result["welch_difference"]["estimate"], -1)
        c = np.array([r["labor_error_fraction"] for r in data["auditors"] if r["arm"] == "conventional"])
        l = np.array([r["labor_error_fraction"] for r in data["auditors"] if r["arm"] == "linked"])
        expected_se = math.sqrt(np.var(c, ddof=1) / 6 + np.var(l, ddof=1) / 6)
        self.assertAlmostEqual(result["welch_difference"]["se"], expected_se)
        self.assertEqual(result["independent_unit"], "auditor")
        self.assertFalse(result["case_resampling"])

    def test_audit_planning_pooled_variance_and_grid(self):
        data = audit_fixture()
        result = stats.plan_audit_from_pilot(data)
        expected_variance = np.var([.02 + i * .035 for i in range(6)], ddof=1)
        self.assertAlmostEqual(result["pooled_pilot_variance"], expected_variance)
        self.assertEqual([x["auditors_per_arm"] for x in result["candidates"]], [12, 24, 36, 48, 72])
        for row in result["candidates"]:
            n = row["auditors_per_arm"]
            expected = t.ppf(.975, 2 * n - 2) * math.sqrt(expected_variance * 2 / n)
            self.assertAlmostEqual(row["projected_halfwidth"], expected)
            self.assertEqual(n % 4, 0)
        eligible = [r["auditors_per_arm"] for r in result["candidates"] if r["meets_target"]]
        self.assertEqual(result["selected_auditors_per_arm"], min(eligible))

    def test_audit_refuses_design_mismatch_missing_scores_and_degenerate_pilot(self):
        data = audit_fixture()
        data["assignment_design"] = "stratified"
        with self.assertRaises(ValueError):
            stats.analyse_auditors(data)
        data = audit_fixture()
        data["auditors"][0]["score_complete"] = False
        with self.assertRaises(ValueError):
            stats.analyse_auditors(data)
        data = audit_fixture()
        for row in data["auditors"]:
            row["labor_error_fraction"] = 0
        self.assertEqual(stats.plan_audit_from_pilot(data)["status"], "not_ready")

    def test_cli_preserves_constructed_tag_and_refuses_empirical_label(self):
        script = Path(stats.__file__)
        with tempfile.TemporaryDirectory(prefix="p14-statistical-check-") as directory:
            path = Path(directory) / "constructed_input.json"
            path.write_text(json.dumps(work_fixture()), encoding="utf-8")
            good = subprocess.run([sys.executable, str(script), "analyse", str(path)], capture_output=True, text=True)
            self.assertEqual(good.returncode, 0, good.stderr)
            result = json.loads(good.stdout)
            self.assertEqual(result["analysis_kind"], "constructed_check")
            self.assertFalse(result["empirical_findings"])
            bad = subprocess.run([sys.executable, str(script), "analyse", str(path), "--empirical"], capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("cannot be labelled empirical", json.loads(bad.stdout)["reason"])

    def test_reconciler_to_analysis_actual_constructed_fixture_contract(self):
        from reconcile_worklog import reconcile
        root = Path(__file__).resolve().parents[1]
        fixture = root / "fixtures" / "constructed_two_arm.json"
        raw = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(raw["record_kind"], "constructed_test")
        summary = reconcile(raw, evidence_root=fixture.parent)
        saved_summary = json.loads((fixture.parent / "constructed_two_arm_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary, saved_summary)
        result = stats.analyse_dyads(summary)
        self.assertEqual(result["record_kind"], "constructed_test")
        self.assertAlmostEqual(result["accounting"]["F"], .3)
        self.assertAlmostEqual(result["full"]["ratio"], 1)
        self.assertEqual(result["accounting"]["interval_status"], "insufficient_independent_units")
        self.assertIsNone(result["quality_qualified"])


def run_and_record():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StatisticalChecks)
    names = [test.id().split(".")[-1] for test in suite]
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    root = Path(__file__).resolve().parents[1]
    report = {
        "record_kind": "constructed_test",
        "schema_version": "P14-STAT-VERIFICATION/0.1",
        "status": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "test_names": names,
        "failures": [{"test": test.id(), "traceback": trace} for test, trace in result.failures],
        "errors": [{"test": test.id(), "traceback": trace} for test, trace in result.errors],
        "numpy_version": np.__version__,
        "scipy_version": scipy.__version__,
        "python_version": sys.version.split()[0],
        "script_sha256": hashlib.sha256(Path(stats.__file__).read_bytes()).hexdigest(),
        "tests_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "constructed_primary_identity": stats.analyse_dyads(work_fixture()),
        "constructed_precision_rule_example": stats.plan_main_from_pilot(pilot_fixture()),
        "constructed_pilot_sensitivity_example": stats.pilot_sensitivity(pilot_fixture()),
        "constructed_audit_rule_example": stats.plan_audit_from_pilot(audit_fixture()),
        "interpretation": "Checks validate calculations and refusal branches on constructed inputs. No human observations, empirical effect estimates, power or coverage validation.",
    }
    destination = root / "verification" / "STATISTICAL_CHECKS_P3.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Verification receipt: {destination}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run_and_record())
