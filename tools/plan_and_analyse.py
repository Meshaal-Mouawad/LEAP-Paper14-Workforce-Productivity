#!/usr/bin/env python3
"""Prospective LEAP Paper 14 estimands and precision rules; no study data bundled.

Commands: analyse, plan, pilot-sensitivity, audit-analyse, audit-plan.
Each reads one JSON file.
Work input is a P14-WORK/0.1 reconciliation summary with record_kind,
schema_version and dyads. Audit input has the same provenance fields and
auditors[{auditor_id, arm: conventional|linked, labor_error_fraction}].
Audit assignment is complete_balanced_unstratified; observations are already
aggregated over the fixed portfolio for each independent auditor.

All estimates use arm totals (ratios of arithmetic means), not averages of
individual productivity ratios. Classification bounds and sampling intervals
are separate. The code preserves input provenance and rejects --empirical for
constructed_test inputs. Scientific validation requires P4 observations.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import t

ARMS = ("human", "ai")
AUDIT_ARMS = ("conventional", "linked")
KINDS = {"constructed_test", "human_observation"}
HOUR_MS = 3_600_000.0
BOOTSTRAP_DRAWS = 10_000
DEFAULT_SEED = 141126
AUDIT_DESIGN = "complete_balanced_unstratified"


def _number(value: Any, name: str, *, integer: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a nonnegative finite number")
    result = float(value)
    if not math.isfinite(result) or result < 0 or (integer and result != int(result)):
        raise ValueError(f"{name} must be a nonnegative finite {'integer' if integer else 'number'}")
    return result


def _header(data: dict[str, Any], purpose: str) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("record_kind") not in KINDS:
        raise ValueError("record_kind must be constructed_test or human_observation")
    if not isinstance(data.get("schema_version"), str) or not data["schema_version"]:
        raise ValueError("schema_version is required")
    return {
        "schema_version": "P14-STAT/0.1",
        "source_schema_version": data["schema_version"],
        "record_kind": data["record_kind"],
        "analysis_kind": "constructed_check" if data["record_kind"] == "constructed_test" else "observed_analysis",
        "purpose": purpose,
        "empirical_findings": data["record_kind"] == "human_observation",
    }


def _work(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    _header(data, "validation")
    rows = data.get("dyads")
    if not isinstance(rows, list) or not rows:
        raise ValueError("dyads must be a nonempty list")
    groups: dict[str, list[dict[str, Any]]] = {a: [] for a in ARMS}
    ids: set[str] = set()
    for raw in rows:
        if not isinstance(raw, dict):
            raise ValueError("each dyad must be an object")
        row = dict(raw)
        ident, arm = row.get("dyad_id"), row.get("arm")
        if not isinstance(ident, str) or not ident or ident in ids:
            raise ValueError("dyad_id must be a unique nonempty string")
        ids.add(ident)
        if arm not in ARMS:
            raise ValueError(f"{ident}: arm must be human or ai")
        row["Y"] = _number(row.get("Y"), f"{ident}.Y", integer=True)
        if row["Y"] > 4:
            raise ValueError(f"{ident}: fixed portfolio permits at most four accepted outputs")
        if "Y_quality" not in row:
            raise ValueError(f"{ident}: Y_quality must be numeric or null")
        if row["Y_quality"] is not None:
            row["Y_quality"] = _number(row["Y_quality"], f"{ident}.Y_quality", integer=True)
            if row["Y_quality"] > row["Y"]:
                raise ValueError(f"{ident}: quality-qualified output cannot exceed operational output")
        if not isinstance(row.get("capture_complete"), bool):
            raise ValueError(f"{ident}: capture_complete must be boolean")
        for key in ("U_ms", "availability_ms", "research_ms"):
            row[key] = _number(row.get(key), f"{ident}.{key}", integer=True)
        if row["capture_complete"]:
            for key in ("D_ms", "L_ms"):
                row[key] = _number(row.get(key), f"{ident}.{key}", integer=True)
            row["observed_D_ms"], row["observed_L_ms"] = row["D_ms"], row["L_ms"]
            if row["D_ms"] + row["U_ms"] > row["L_ms"]:
                raise ValueError(f"{ident}: D+U cannot exceed full active labor")
            if "capacity_bound_ms" in row:
                cap = _number(row["capacity_bound_ms"], f"{ident}.capacity_bound_ms", integer=True)
                if cap < row["L_ms"] + row["availability_ms"]:
                    raise ValueError(f"{ident}: capacity bound is below observed active labor plus inactive required availability")
                row["capacity_bound_ms"] = cap
        else:
            if row.get("D_ms") is not None or row.get("L_ms") is not None:
                raise ValueError(f"{ident}: unresolved physical time requires null D_ms and L_ms")
            for key in ("observed_D_ms", "observed_L_ms", "capacity_bound_ms"):
                row[key] = _number(row.get(key), f"{ident}.{key}", integer=True)
            if row["observed_D_ms"] + row["U_ms"] > row["observed_L_ms"]:
                raise ValueError(f"{ident}: known D+U exceeds observed active labor")
            if row["capacity_bound_ms"] < row["observed_L_ms"] + row["availability_ms"]:
                raise ValueError(f"{ident}: capacity bound is below observed active labor plus inactive required availability")
        groups[arm].append(row)
    if any(not groups[a] for a in ARMS):
        raise ValueError("both randomized arms must be represented")
    if len(groups["human"]) != len(groups["ai"]):
        raise ValueError("complete balanced assignment requires both full dyad lists; retain incomplete dyads rather than delete them")
    for arm in ARMS:
        groups[arm].sort(key=lambda x: x["dyad_id"])
    return groups


def _array(rows: list[dict[str, Any]], key: str) -> np.ndarray:
    return np.asarray([r[key] for r in rows], dtype=float)


def _welch(estimate: float, values_0: np.ndarray, values_1: np.ndarray) -> dict[str, Any]:
    """Variance of a difference from independent-unit values/influence values."""
    n0, n1 = len(values_0), len(values_1)
    result: dict[str, Any] = {"estimate": float(estimate), "ci95": None, "se": None, "df": None}
    if min(n0, n1) < 2:
        return result | {"status": "insufficient_independent_units"}
    v0, v1 = float(np.var(values_0, ddof=1) / n0), float(np.var(values_1, ddof=1) / n1)
    if v0 + v1 <= np.finfo(float).eps:
        return result | {"status": "degenerate_variance"}
    se = math.sqrt(v0 + v1)
    df = (v0 + v1) ** 2 / (v0 * v0 / (n0 - 1) + v1 * v1 / (n1 - 1))
    halfwidth = float(t.ppf(0.975, df)) * se
    return result | {"status": "estimated", "se": se, "df": df,
                     "ci95": [float(estimate - halfwidth), float(estimate + halfwidth)]}


def _exp_interval(interval: list[float] | None) -> list[float | None] | None:
    if interval is None:
        return None
    return [math.exp(v) if v < math.log(np.finfo(float).max) else None for v in interval]


def _jackknife_accounting(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    variances, estimates, counts = [], [], []
    for arm in ARMS:
        d, labor = _array(groups[arm], "D_ms"), _array(groups[arm], "L_ms")
        n = len(d)
        if n < 2 or np.any(d.sum() - d <= 0) or np.any(labor.sum() - labor <= 0):
            return {"status": "undefined_leave_one_out", "delta_ci95": None, "factor_ci95": None}
        f = np.log(d.sum() - d) - np.log(labor.sum() - labor)
        variances.append(float((n - 1) / n * np.sum((f - f.mean()) ** 2)))
        estimates.append(float(math.log(d.sum() / labor.sum())))
        counts.append(n)
    delta, variance = estimates[1] - estimates[0], sum(variances)
    if variance <= np.finfo(float).eps:
        return {"status": "degenerate_variance", "delta_ci95": None, "factor_ci95": None}
    df = min(counts) - 1
    halfwidth = float(t.ppf(0.975, df)) * math.sqrt(variance)
    interval = [delta - halfwidth, delta + halfwidth]
    return {"status": "estimated", "method": "whole_dyad_delete_one_jackknife",
            "variance": variance, "df": df, "delta_ci95": interval,
            "factor_ci95": _exp_interval(interval)}


def _accounting(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    influence, logs = {}, {}
    for arm in ARMS:
        d, labor = _array(groups[arm], "D_ms"), _array(groups[arm], "L_ms")
        if d.sum() <= 0 or labor.sum() <= 0:
            return {"status": "undefined_nonpositive_denominator", "Delta": None, "F": None}
        influence[arm] = d / d.mean() - labor / labor.mean()
        logs[arm] = math.log(d.mean() / labor.mean())
    delta = logs["ai"] - logs["human"]
    uncertainty = _welch(delta, influence["human"], influence["ai"])
    return {"status": "estimated", "Delta": delta, "F": math.exp(delta),
            "method": "joint_dyad_delta_welch", "interval_status": uncertainty["status"],
            "delta_ci95": uncertainty["ci95"], "factor_ci95": _exp_interval(uncertainty["ci95"]),
            "se": uncertainty["se"], "df": uncertainty["df"],
            "jackknife_sensitivity": _jackknife_accounting(groups)}


def _rate_contrast(groups: dict[str, list[dict[str, Any]]], outcome: str, denominator: str) -> dict[str, Any]:
    totals, rates, influences = {}, {}, {}
    for arm in ARMS:
        y, den = _array(groups[arm], outcome), _array(groups[arm], denominator)
        totals[arm] = {"output": float(y.sum()), "denominator_ms": float(den.sum())}
        if den.sum() <= 0:
            return {"status": "undefined_nonpositive_denominator", "arm_totals": totals,
                    "arm_rates_per_person_hour": None, "ratio": None, "difference": None}
        rates[arm] = float(HOUR_MS * y.sum() / den.sum())
        influences[arm] = HOUR_MS * (y - y.mean() / den.mean() * den) / den.mean()
    difference = rates["ai"] - rates["human"]
    if any(totals[a]["output"] == 0 for a in ARMS):
        return {"status": "zero_output_arm", "arm_totals": totals,
                "arm_rates_per_person_hour": rates, "difference": difference,
                "difference_ci95": None,
                "ratio": 0.0 if totals["human"]["output"] > 0 else None, "ratio_ci95": None,
                "reason": "Both positive arm outputs are required for the prespecified log-ratio interval; no continuity correction."}
    uncertainty = _welch(difference, influences["human"], influences["ai"])
    log_influences = {}
    for arm in ARMS:
        y, den = _array(groups[arm], outcome), _array(groups[arm], denominator)
        log_influences[arm] = y / y.mean() - den / den.mean()
    ratio = rates["ai"] / rates["human"]
    log_uncertainty = _welch(math.log(ratio), log_influences["human"], log_influences["ai"])
    return {"status": "estimated", "arm_totals": totals, "arm_rates_per_person_hour": rates,
            "difference": difference, "difference_ci95": uncertainty["ci95"],
            "difference_interval_status": uncertainty["status"],
            "ratio": ratio, "ratio_ci95": _exp_interval(log_uncertainty["ci95"]),
            "ratio_interval_status": log_uncertainty["status"]}


def _ratio_bounds(numerator: float, lower_den: float, upper_den: float, scale: float = 1) -> dict[str, Any]:
    if upper_den <= 0:
        return {"status": "undefined_zero_denominator", "lower": None, "upper": None}
    return {"status": "bounded", "lower": scale * numerator / upper_den,
            "upper": scale * numerator / lower_den if lower_den > 0 else (0.0 if numerator == 0 else None),
            "upper_unbounded": lower_den == 0 and numerator > 0}


def _identification_bounds(groups: dict[str, list[dict[str, Any]]], outcome: str = "Y") -> dict[str, Any]:
    arms, shares = {}, {}
    for arm in ARMS:
        rows = groups[arm]
        base_l = sum(r["observed_L_ms"] for r in rows)
        base_d = sum(r["observed_D_ms"] for r in rows)
        unclassified = sum(r["U_ms"] for r in rows)
        missing_capacity = sum(r["capacity_bound_ms"] - r["availability_ms"] - r["observed_L_ms"]
                               for r in rows if not r["capture_complete"])
        high_l, high_d = base_l + missing_capacity, base_d + unclassified + missing_capacity
        y = sum(r[outcome] for r in rows)
        arms[arm] = {"output": y, "L_ms": [base_l, high_l], "D_ms": [base_d, high_d],
                     "full_rate_per_person_hour": _ratio_bounds(y, base_l, high_l, HOUR_MS),
                     "production_rate_per_person_hour": _ratio_bounds(y, base_d, high_d, HOUR_MS)}
        if high_l > 0:
            # Unknown physical time can all be additional verification (minimum)
            # or production (maximum). These preserve D<=L, unlike independent
            # rectangle bounds for numerator and denominator.
            shares[arm] = (base_d / high_l, high_d / high_l)
        else:
            shares[arm] = None
    factor: dict[str, Any] = {"status": "undefined_zero_labor", "lower": None, "upper": None}
    if all(shares[a] is not None for a in ARMS):
        ai_lo, ai_hi = shares["ai"]
        h_lo, h_hi = shares["human"]
        if h_hi > 0:
            factor = {"status": "bounded", "lower": ai_lo / h_hi,
                      "upper": ai_hi / h_lo if h_lo > 0 else None,
                      "upper_unbounded": h_lo == 0}
    log_factor: dict[str, Any] = {"status": "undefined", "lower": None, "upper": None}
    if factor["status"] == "bounded" and factor["upper"] != 0:
        lo, hi = factor["lower"], factor["upper"]
        log_factor = {"status": "bounded", "lower": math.log(lo) if lo > 0 else None,
                      "upper": math.log(hi) if hi is not None else None,
                      "lower_unbounded": lo == 0, "upper_unbounded": hi is None}
    return {"kind": "identification_bounds_not_sampling_CI", "arms": arms, "F": factor, "Delta": log_factor,
            "assumption": "Active labor is bounded by observed labor and role-by-task-window capacity less known inactive required availability; further known inactive states can tighten this conservative ceiling."}


def analyse_dyads(data: dict[str, Any]) -> dict[str, Any]:
    out, groups = _header(data, "workforce_accounting_analysis"), _work(data)
    complete = all(r["capture_complete"] for rows in groups.values() for r in rows)
    classified = all(r["U_ms"] == 0 for rows in groups.values() for r in rows)
    quality_complete = all(r["Y_quality"] is not None for rows in groups.values() for r in rows)
    out |= {"independent_unit": "dyad", "arm_dyads": {a: len(groups[a]) for a in ARMS},
            "capture_complete": complete, "classification_complete": classified,
            "quality_reference_complete": quality_complete,
            "research_ms": {a: sum(r["research_ms"] for r in groups[a]) for a in ARMS},
            "availability_ms": {a: sum(r["availability_ms"] for r in groups[a]) for a in ARMS}}
    if not complete:
        out |= {"status": "bounded_missing_physical_time", "full": None, "production": None,
                "accounting": None, "identification_bounds": _identification_bounds(groups),
                "quality_qualified": _identification_bounds(groups, "Y_quality") if quality_complete else None,
                "sampling_intervals": None, "complete_case_deletion": False}
        return out
    out["full"] = _rate_contrast(groups, "Y", "L_ms")
    for rows in groups.values():
        for row in rows:
            row["capacity_committed_ms"] = row["L_ms"] + row["availability_ms"]
    out["capacity_committed_sensitivity"] = _rate_contrast(groups, "Y", "capacity_committed_ms")
    if classified:
        out |= {"status": "analysed", "production": _rate_contrast(groups, "Y", "D_ms"),
                "accounting": _accounting(groups), "identification_bounds": None}
    else:
        out |= {"status": "bounded_unclassified_active_time", "production": None,
                "accounting": None, "identification_bounds": _identification_bounds(groups)}
    out["quality_qualified"] = None if not quality_complete else {
        "full": _rate_contrast(groups, "Y_quality", "L_ms"),
        "production": _rate_contrast(groups, "Y_quality", "D_ms") if classified else None,
    }
    return out


def _plan_validated_pilot_groups(groups: dict[str, list[dict[str, Any]]], seed: int) -> dict[str, Any]:
    """Internal calculation for the validated original or one-dyad-deletion pilot.

    Public planning still requires six dyads per arm. Only the sensitivity
    command supplies remaining 5/6 groups to this internal calculation.
    """
    out = {"target_log_halfwidth": math.log(1.10), "target_multiplicative_halfwidth": 1.10,
            "bootstrap_draws": BOOTSTRAP_DRAWS, "seed": seed, "selected_total_dyads": None,
            "pilot_excluded_from_main": True, "uses_observed_treatment_effect": False,
            "planning_guarantee": False,
            "manual_pre_main_diagnostic": "Review pilot-sensitivity output and document any pilot extension/amendment decision before main freeze."}
    if any(not r["capture_complete"] or r["U_ms"] != 0 for rows in groups.values() for r in rows):
        return out | {"status": "not_ready", "reason": "Resolve physical time and U classification before precision planning."}
    rng, allowances = np.random.default_rng(seed), {}
    for coded_arm, arm in zip(("A", "B"), ARMS):
        d, labor = _array(groups[arm], "D_ms"), _array(groups[arm], "L_ms")
        pilot_n = len(d)
        if np.any(d <= 0) or np.any(labor <= 0):
            return out | {"status": "not_ready", "reason": "Positive pilot dyad D and L are required for this bootstrap planning rule."}
        u = d / d.mean() - labor / labor.mean()
        variance = float(np.var(u, ddof=1))
        if variance <= np.finfo(float).eps:
            return out | {"status": "not_ready", "reason": "Degenerate pilot influence variance; no precision claim can be projected."}
        indices = rng.integers(0, pilot_n, size=(BOOTSTRAP_DRAWS, pilot_n))
        bd, bl = d[indices], labor[indices]
        bu = bd / bd.mean(axis=1, keepdims=True) - bl / bl.mean(axis=1, keepdims=True)
        bootstrap_variances = np.var(bu, axis=1, ddof=1)
        q90 = float(np.quantile(bootstrap_variances, 0.90, method="linear"))
        if not math.isfinite(q90) or q90 <= np.finfo(float).eps:
            return out | {"status": "not_ready", "reason": "Degenerate bootstrap variance distribution."}
        allowances[coded_arm] = {"pilot_dyads": pilot_n,
                                "sample_influence_variance": variance, "bootstrap_variance_q90": q90,
                                "planning_variance": max(q90, 1.5 * variance),
                                "max_squared_influence_share": float(np.max(u * u) / np.sum(u * u))}
    total_variance = sum(v["planning_variance"] for v in allowances.values())
    candidates = []
    for total_n in range(32, 257, 8):
        n = total_n // 2
        halfwidth = float(t.ppf(0.975, n - 1)) * math.sqrt(total_variance / n)
        candidates.append({"total_dyads": total_n, "dyads_per_arm": n,
                           "projected_log_halfwidth": halfwidth, "meets_target": halfwidth <= math.log(1.10)})
    chosen = next((c["total_dyads"] for c in candidates if c["meets_target"]), None)
    return out | {"status": "planned" if chosen is not None else "target_not_met_within_ceiling",
                  "selected_total_dyads": chosen, "coded_arm_variances": allowances, "candidates": candidates,
                  "floor_rationale": "Four dyads per each of four task orders per arm; planning floor, not a power threshold.",
                  "variance_allowance": "max(bootstrap variance 90th percentile, 1.5 times pilot variance); not a calibrated upper confidence bound."}


def plan_main_from_pilot(data: dict[str, Any], seed: int = DEFAULT_SEED) -> dict[str, Any]:
    out, groups = _header(data, "main_workforce_precision_plan"), _work(data)
    if any(len(groups[a]) != 6 for a in ARMS):
        raise ValueError("main precision rule requires exactly twelve external pilot dyads, six per arm")
    return out | _plan_validated_pilot_groups(groups, seed)


def pilot_sensitivity(data: dict[str, Any], seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Run the prespecified diagnostic without replacing the original main-N plan."""
    out, groups = _header(data, "leave_one_dyad_pilot_sensitivity"), _work(data)
    if any(len(groups[a]) != 6 for a in ARMS):
        raise ValueError("pilot sensitivity requires the original balanced twelve-dyad pilot, six per arm")
    baseline = _plan_validated_pilot_groups(groups, seed)
    baseline_n = baseline["selected_total_dyads"]
    out |= {"seed": seed, "bootstrap_draws_per_arm_per_run": BOOTSTRAP_DRAWS,
            "baseline_status": baseline["status"], "baseline_selected_total_dyads": baseline_n,
            "primary_plan_unchanged": True, "planning_guarantee": False,
            "thresholds": {"absolute_grid_step_change": 2, "main_grid_step": 8,
                           "max_squared_influence_share_strictly_greater_than": 0.5},
            "deletions": []}
    if baseline["status"] == "not_ready":
        return out | {"status": "not_ready", "reason": baseline["reason"],
                      "requires_pilot_extension_decision": True}
    baseline_flags = []
    if baseline_n is None:
        baseline_flags.append("baseline_not_feasible_within_ceiling")
    for code, values in baseline["coded_arm_variances"].items():
        if values["max_squared_influence_share"] > 0.5:
            baseline_flags.append(f"influence_concentration_gt_0_5:{code}")
    for arm in ARMS:
        for deleted in groups[arm]:
            remaining = {a: [r for r in groups[a] if r["dyad_id"] != deleted["dyad_id"]] for a in ARMS}
            result = _plan_validated_pilot_groups(remaining, seed)
            selected = result["selected_total_dyads"]
            flags = []
            step_change = None if selected is None or baseline_n is None else (selected - baseline_n) // 8
            if step_change is not None and abs(step_change) >= 2:
                flags.append("sample_size_shift_ge_2_grid_steps")
            if baseline_n is not None and selected is None:
                flags.append("loss_of_feasibility")
            if result["status"] == "not_ready":
                flags.append("variance_calculation_not_ready")
            for code, values in result.get("coded_arm_variances", {}).items():
                if values["max_squared_influence_share"] > 0.5:
                    flags.append(f"influence_concentration_gt_0_5:{code}")
            out["deletions"].append({
                "deleted_dyad_id": deleted["dyad_id"], "deleted_arm": arm,
                "remaining_dyads": {a: len(remaining[a]) for a in ARMS},
                "status": result["status"], "selected_total_dyads": selected,
                "signed_main_grid_step_change": step_change,
                "coded_arm_variances": result.get("coded_arm_variances"),
                "reason": result.get("reason"), "instability_flags": flags,
            })
    unstable = bool(baseline_flags or any(r["instability_flags"] for r in out["deletions"]))
    return out | {"status": "diagnostic_completed", "baseline_instability_flags": baseline_flags,
                  "baseline_coded_arm_variances": baseline["coded_arm_variances"],
                  "material_instability": unstable, "requires_pilot_extension_decision": unstable,
                  "interpretation": "Prespecified diagnostic flags prompt an extension/amendment decision; they do not replace the original sample rule or establish calibrated precision."}


def _audit(data: dict[str, Any]) -> dict[str, np.ndarray]:
    _header(data, "validation")
    if data.get("assignment_design", AUDIT_DESIGN) != AUDIT_DESIGN:
        raise ValueError("audit scaffold requires complete_balanced_unstratified assignment")
    rows = data.get("auditors")
    if not isinstance(rows, list) or not rows:
        raise ValueError("auditors must be a nonempty list")
    groups: dict[str, list[tuple[str, float]]] = {a: [] for a in AUDIT_ARMS}
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each auditor must be an object")
        ident, arm = row.get("auditor_id"), row.get("arm")
        if not isinstance(ident, str) or not ident or ident in ids or arm not in AUDIT_ARMS:
            raise ValueError("unique auditor_id and conventional|linked arm are required")
        ids.add(ident)
        if row.get("score_complete", True) is not True:
            raise ValueError("resolve missing portfolio error scores; no complete-case auditor deletion")
        error = _number(row.get("labor_error_fraction"), f"{ident}.labor_error_fraction")
        groups[arm].append((ident, error))
    if len(groups["conventional"]) != len(groups["linked"]) or len(groups["conventional"]) < 2:
        raise ValueError("complete balanced audit requires equal arms with at least two auditors each")
    return {arm: np.asarray([v for _, v in sorted(groups[arm])], dtype=float) for arm in AUDIT_ARMS}


def analyse_auditors(data: dict[str, Any]) -> dict[str, Any]:
    out, groups = _header(data, "matched_information_audit_analysis"), _audit(data)
    c, linked = groups["conventional"], groups["linked"]
    difference = float(linked.mean() - c.mean())
    return out | {"status": "analysed", "assignment_design": AUDIT_DESIGN,
                  "independent_unit": "auditor", "portfolio_inference": "conditional_on_fixed_cases",
                  "auditors_per_arm": len(c),
                  "mean_labor_error_fraction": {"conventional": float(c.mean()), "linked": float(linked.mean())},
                  "contrast": "linked_minus_conventional; negative means less reconstruction error",
                  "welch_difference": _welch(difference, c, linked),
                  "case_resampling": False, "error_fraction_upper_bound": None}


def plan_audit_from_pilot(data: dict[str, Any]) -> dict[str, Any]:
    out, groups = _header(data, "main_audit_precision_plan"), _audit(data)
    c, linked = groups["conventional"], groups["linked"]
    if len(c) != 6 or len(linked) != 6:
        raise ValueError("audit planning requires twelve external pilot auditors, six per view")
    pooled_variance = float(((len(c) - 1) * np.var(c, ddof=1) + (len(linked) - 1) * np.var(linked, ddof=1)) / (len(c) + len(linked) - 2))
    out |= {"assignment_design": AUDIT_DESIGN, "target_absolute_halfwidth": 0.05,
            "pilot_excluded_from_main": True, "planning_guarantee": False,
            "pooled_pilot_variance": pooled_variance, "selected_auditors_per_arm": None}
    if pooled_variance <= np.finfo(float).eps:
        return out | {"status": "not_ready", "reason": "Degenerate pilot variance; no precision projection."}
    candidates = []
    for n in (12, 24, 36, 48, 72):
        halfwidth = float(t.ppf(0.975, 2 * n - 2)) * math.sqrt(pooled_variance * 2 / n)
        candidates.append({"auditors_per_arm": n, "projected_halfwidth": halfwidth,
                           "meets_target": halfwidth <= 0.05})
    selected = next((r["auditors_per_arm"] for r in candidates if r["meets_target"]), None)
    return out | {"status": "planned" if selected is not None else "target_not_met_within_ceiling",
                  "selected_auditors_per_arm": selected, "candidates": candidates,
                  "four_order_sequences_balanced_per_arm": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("analyse", "plan", "pilot-sensitivity", "audit-analyse", "audit-plan"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--empirical", action="store_true", help="Require genuine human_observation provenance")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if args.empirical and data.get("record_kind") != "human_observation":
            raise ValueError("constructed_test inputs cannot be labelled empirical findings")
        functions = {"analyse": analyse_dyads, "plan": lambda d: plan_main_from_pilot(d, args.seed),
                     "pilot-sensitivity": lambda d: pilot_sensitivity(d, args.seed),
                     "audit-analyse": analyse_auditors, "audit-plan": plan_audit_from_pilot}
        result = functions[args.command](data)
        text = json.dumps(result, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        return 2 if result.get("status") in {"not_ready", "target_not_met_within_ceiling"} else 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}, allow_nan=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
