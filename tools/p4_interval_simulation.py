#!/usr/bin/env python3
"""Finite-support, explicitly simulated P4 interval diagnostic for LEAP Paper 14.

The frozen configuration defines bounded person-minute profiles and exact
population targets. This file does not alter the human-study protocol or its
analysis implementation. It verifies its batch calculation against the actual
P3 implementation, then evaluates interval coverage under the frozen models.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import platform
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import __version__ as scipy_version
from scipy.stats import t


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def target(scenario: dict) -> dict:
    result = {}
    shares = {}
    for arm in ("human", "ai"):
        pop = scenario[arm]
        probs = [Fraction(str(p)) for p in pop["probabilities"]]
        if sum(probs) != 1:
            raise ValueError("Population probabilities must sum to one exactly")
        d = sum(p * Fraction(str(x[0])) for p, x in zip(probs, pop["profiles_minutes"]))
        labor = sum(p * Fraction(str(x[1])) for p, x in zip(probs, pop["profiles_minutes"]))
        shares[arm] = d / labor
        result[arm] = {"mean_D_minutes": float(d), "mean_L_minutes": float(labor),
                       "production_share": float(shares[arm]),
                       "mean_D_exact": str(d), "mean_L_exact": str(labor)}
    factor = shares["ai"] / shares["human"]
    return {"arms": result, "F_exact": str(factor), "F": float(factor),
            "Delta": math.log(float(factor))}


def batch_estimates(d_h: np.ndarray, l_h: np.ndarray,
                    d_a: np.ndarray, l_a: np.ndarray) -> dict[str, np.ndarray]:
    """Vectorized joint-dyad delta/Welch and unchanged jackknife conventions."""
    n = d_h.shape[1]
    if any(x.shape != d_h.shape for x in (l_h, d_a, l_a)) or n < 2:
        raise ValueError("Require equally shaped replicate × dyad matrices, n>=2")
    f_h = np.log(d_h.mean(axis=1) / l_h.mean(axis=1))
    f_a = np.log(d_a.mean(axis=1) / l_a.mean(axis=1))
    delta = f_a - f_h
    u_h = d_h / d_h.mean(axis=1, keepdims=True) - l_h / l_h.mean(axis=1, keepdims=True)
    u_a = d_a / d_a.mean(axis=1, keepdims=True) - l_a / l_a.mean(axis=1, keepdims=True)
    v_h, v_a = np.var(u_h, axis=1, ddof=1) / n, np.var(u_a, axis=1, ddof=1) / n
    variance = v_h + v_a
    defined = np.isfinite(variance) & (variance > np.finfo(float).eps)
    df = np.full(len(delta), np.nan)
    half = np.full(len(delta), np.nan)
    df[defined] = variance[defined] ** 2 / ((v_h[defined] ** 2 + v_a[defined] ** 2) / (n - 1))
    half[defined] = t.ppf(0.975, df[defined]) * np.sqrt(variance[defined])
    jvars = []
    for d, labor in ((d_h, l_h), (d_a, l_a)):
        deleted = np.log(d.sum(axis=1, keepdims=True) - d) - np.log(labor.sum(axis=1, keepdims=True) - labor)
        jvars.append((n - 1) / n * np.sum((deleted - deleted.mean(axis=1, keepdims=True)) ** 2, axis=1))
    jvar = jvars[0] + jvars[1]
    jdefined = np.isfinite(jvar) & (jvar > np.finfo(float).eps)
    jhalf = np.full(len(delta), np.nan)
    jhalf[jdefined] = t.ppf(0.975, n - 1) * np.sqrt(jvar[jdefined])
    return {"delta": delta, "factor": np.exp(delta), "primary_se": np.sqrt(variance),
            "primary_df": df, "primary_defined": defined,
            "primary_low": delta - half, "primary_high": delta + half,
            "jackknife_defined": jdefined, "jackknife_variance": jvar,
            "jackknife_low": delta - jhalf, "jackknife_high": delta + jhalf}


def sample_population(rng: np.random.Generator, pop: dict, n: int, reps: int):
    profiles = np.asarray(pop["profiles_minutes"], dtype=float)
    labels = rng.choice(len(profiles), size=(reps, n), p=pop["probabilities"])
    counts = np.stack([(labels == i).sum(axis=1) for i in range(len(profiles))], axis=1)
    return profiles[labels, 0], profiles[labels, 1], counts.astype(np.int16)


def crosscheck(config: dict, implementation: Path) -> dict:
    """Independent generated samples sent through the existing public analysis."""
    spec = importlib.util.spec_from_file_location("p14_frozen_analysis", implementation)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rng = np.random.default_rng(config["crosscheck_seed"])
    checks = []
    max_difference = 0.0
    for scenario in config["scenarios"]:
        for n in (3, 7, 16, 33):
            dh, lh, _ = sample_population(rng, scenario["human"], n, 3)
            da, la, _ = sample_population(rng, scenario["ai"], n, 3)
            batch = batch_estimates(dh, lh, da, la)
            for k in range(3):
                rows = []
                for arm, d, labor in (("human", dh[k], lh[k]), ("ai", da[k], la[k])):
                    rows += [{"dyad_id": f"XC_{arm}_{j:03}", "arm": arm,
                              "Y": 4, "Y_quality": None,
                              "D_ms": int(dj * 60000), "L_ms": int(lj * 60000),
                              "U_ms": 0, "availability_ms": 0, "research_ms": 0,
                              "capacity_bound_ms": 360 * 60000, "capture_complete": True}
                             for j, (dj, lj) in enumerate(zip(d, labor))]
                actual = module.analyse_dyads({"schema_version": "P14-WORK/0.1",
                                               "record_kind": "constructed_test", "dyads": rows})["accounting"]
                comparisons = [(batch["delta"][k], actual["Delta"]),
                               (batch["factor"][k], actual["F"])]
                assert bool(batch["primary_defined"][k]) == (actual["delta_ci95"] is not None)
                if batch["primary_defined"][k]:
                    comparisons += [(batch["primary_low"][k], actual["delta_ci95"][0]),
                                    (batch["primary_high"][k], actual["delta_ci95"][1]),
                                    (batch["primary_se"][k], actual["se"]),
                                    (batch["primary_df"][k], actual["df"])]
                jk = actual["jackknife_sensitivity"]
                assert bool(batch["jackknife_defined"][k]) == (jk["delta_ci95"] is not None)
                if batch["jackknife_defined"][k]:
                    comparisons += [(batch["jackknife_low"][k], jk["delta_ci95"][0]),
                                    (batch["jackknife_high"][k], jk["delta_ci95"][1]),
                                    (batch["jackknife_variance"][k], jk["variance"])]
                for calculated, reference in comparisons:
                    difference = abs(float(calculated) - float(reference))
                    max_difference = max(max_difference, difference)
                    if not np.isclose(calculated, reference, rtol=1e-11, atol=1e-11):
                        raise AssertionError((scenario["id"], n, k, calculated, reference))
                checks.append({"scenario": scenario["id"], "n_per_arm": n,
                               "independent_check_replicate": k, "matched": True})
    # Explicitly exercise the undefined/degenerate convention in both functions.
    dh, lh = np.full((1, 3), 30.0), np.full((1, 3), 45.0)
    da, la = np.full((1, 3), 20.0), np.full((1, 3), 35.0)
    b = batch_estimates(dh, lh, da, la)
    groups = {"human": [{"D_ms": 1800000, "L_ms": 2700000}] * 3,
              "ai": [{"D_ms": 1200000, "L_ms": 2100000}] * 3}
    a = module._accounting(groups)
    assert not b["primary_defined"][0] and a["interval_status"] == "degenerate_variance"
    assert not b["jackknife_defined"][0] and a["jackknife_sensitivity"]["status"] == "degenerate_variance"
    return {"record_kind": "constructed_test", "random_samples_checked": len(checks),
            "explicit_degenerate_case_checked": True, "matched": True,
            "maximum_absolute_numeric_difference": max_difference,
            "reference_implementation": str(implementation),
            "reference_sha256": sha256(implementation), "checks": checks,
            "scope": "Batch calculation equals existing P3 implementation on independent samples; prior19 checks reused."}


def summarize_method(values: dict, prefix: str, truth: dict, reps: int) -> dict:
    lo, hi = values[f"{prefix}_low"], values[f"{prefix}_high"]
    defined = values[f"{prefix}_defined"] & np.isfinite(lo) & np.isfinite(hi)
    covered = defined & (lo <= truth["Delta"]) & (truth["Delta"] <= hi)
    count = int(covered.sum())
    ndefined = int(defined.sum())
    p = count / reps
    return {"nominal_coverage": 0.95, "coverage_all_replicates": p,
            "covered_count": count, "coverage_denominator": reps,
            "coverage_monte_carlo_se": math.sqrt(p * (1 - p) / reps),
            "coverage_defined_only": count / ndefined if ndefined else None,
            "defined_count": ndefined, "undefined_count": reps - ndefined,
            "nonfinite_bounds_count": int((~np.isfinite(lo) | ~np.isfinite(hi)).sum()),
            "median_log_interval_width_defined": float(np.median(hi[defined] - lo[defined])) if ndefined else None,
            "median_factor_interval_width_defined": float(np.median(np.exp(hi[defined]) - np.exp(lo[defined]))) if ndefined else None,
            "coverage_convention": "Undefined intervals count as noncoverage in the all-replication denominator; conditional coverage also shown."}


def report(result: dict, path: Path) -> None:
    lines = ["# P4 simulated interval diagnostic", "", "**Evidence class:** simulated finite-support estimator diagnostic. **Human observations:** zero.",
             "", "## Purpose", "", "Evaluate the finite-sample coverage of the frozen P3 joint dyad delta/Welch interval and its delete-one-dyad jackknife sensitivity. The check targets the unresolved interval approximation; it reuses the verified P3 software tests.",
             "", "## Method", "", "Three bounded populations were fixed before execution. Every support point satisfies 0 < D ≤ 80 person-minutes and 0 ≤ L−D ≤ 200 person-minutes, with L ≤ 360. The support points are transparent stress scenarios. The arm means, production shares and F targets are computed exactly from rational probabilities. Independent dyads are sampled within each arm, with 10,000 replications for each n=16,32,64 per arm. The two interval procedures use the same simulated data in each replication.",
             "", "| Scenario | Human (D,L), person-minutes | AI (D,L), person-minutes | Probabilities | Exact F |", "|---|---|---|---|---|"]
    for s in result["configuration"]["scenarios"]:
        tr = target(s)
        lines.append(f"| {s['label']} | {s['human']['profiles_minutes']} | {s['ai']['profiles_minutes']} | {s['human']['probabilities']} | {tr['F_exact']} = {tr['F']:.6f} |")
    lines += ["", "The frozen source implementation was cross-checked on 36 independently generated balanced samples (n=3,7,16,33) plus an explicit degenerate case. All compared calculations agreed at the recorded tolerance. Undefined intervals count as noncoverage in the main denominator; coverage conditional on defined intervals is also saved. Monte Carlo standard errors describe simulation uncertainty.",
              "", "## Results", "", "| Scenario | Dyads/arm | Primary coverage % (MC SE, pp) | Jackknife coverage % (MC SE, pp) | Bias in F (MC SE) | Median F-width: primary / jackknife | Undefined: primary / jackknife |", "|---|---:|---:|---:|---:|---:|---:|"]
    for cell in result["cells"]:
        p, j = cell["primary"], cell["jackknife"]
        lines.append(f"| {cell['scenario_id']} | {cell['n_per_arm']} | {100*p['coverage_all_replicates']:.2f} ({100*p['coverage_monte_carlo_se']:.2f}) | {100*j['coverage_all_replicates']:.2f} ({100*j['coverage_monte_carlo_se']:.2f}) | {cell['factor_bias']:.6f} ({cell['factor_bias_monte_carlo_se']:.6f}) | {p['median_factor_interval_width_defined']:.4f} / {j['median_factor_interval_width_defined']:.4f} | {p['undefined_count']} / {j['undefined_count']} |")
    lines += ["", "The table contains simulated outcomes from the declared populations. The primary and sensitivity procedures are compared at the same n and on the same replicate draws. Their complete numeric outputs, counts and interval arrays are preserved in RESULTS.json and the per-cell NPZ files.",
              "", "## Interpretation", "", "Read coverage against the nominal 95% level and the stated Monte Carlo error. An interval's programmed confidence level does not establish its achieved coverage under every workload distribution. Retain any undercoverage and the error/width tradeoff when deciding how to validate the primary procedure after the actual pilot. This diagnostic leaves the frozen human-study estimator and sample-selection rule unchanged; it does not select a human sample size.",
              "", "## Limitations", "", "The three finite-support populations are analyst-selected stress models and are not calibrated to observed workers. Their D and additional-labor totals satisfy the protocol's duration envelopes; no full within-task schedule, quality outcome, human attention process or audit response is generated. Results concern the accounting-factor interval under independent dyad sampling and these specific distributions. They establish no observed AI productivity effect, human measurement agreement, power or sample adequacy. Pilot-driven sample selection is outside this fixed-n diagnostic.",
              "", "## Reproduction", "", "Run tools/p4_interval_simulation.py with CONFIG_FROZEN.json and a new output directory. The script checks the frozen configuration/code/reference hashes before execution. EXECUTION_RECEIPT.json records start/end, inputs, exact target derivation, output hashes and cross-check results."]
    path.write_text("\n".join(lines) + "\n")


def plot_results(result: dict, output: Path) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(10.8, 3.65), sharey=True)
    colors = {"primary": "#21689A", "jackknife": "#B95414"}
    labels = {"primary": "Joint delta/Welch", "jackknife": "Dyad jackknife"}
    for ax, scenario in zip(axes, result["configuration"]["scenarios"]):
        cells = [c for c in result["cells"] if c["scenario_id"] == scenario["id"]]
        for method, marker in (("primary", "o"), ("jackknife", "s")):
            xs = np.array([c["n_per_arm"] for c in cells])
            ys = np.array([c[method]["coverage_all_replicates"] for c in cells]) * 100
            err = np.array([c[method]["coverage_monte_carlo_se"] for c in cells]) * 100 * 1.96
            ax.errorbar(xs, ys, yerr=err, color=colors[method], marker=marker,
                        linewidth=1.6, markersize=4, capsize=3, label=labels[method])
        ax.axhline(95, color="#52616C", linestyle=(0, (3, 3)), linewidth=1)
        ax.set_title(scenario["label"], fontsize=11, color="#182F43")
        ax.set_xticks([16, 32, 64])
        ax.set_xlabel("Dyads per arm", fontsize=10)
        ax.grid(axis="y", color="#D9E2E8", linewidth=.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=9)
    min_coverage = min(c[m]["coverage_all_replicates"] * 100 for c in result["cells"] for m in ("primary", "jackknife"))
    axes[0].set_ylim(max(0, 5 * math.floor((min_coverage - 3) / 5)), 100)
    axes[0].set_ylabel("Simulated interval coverage (%)", fontsize=10)
    handles, legend_labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, loc="lower center", bbox_to_anchor=(.5, .015), ncol=2, frameon=False, fontsize=9)
    fig.text(.5, .99, "10,000 replications per cell; error bars: ±1.96 Monte Carlo SE; dashed line: nominal 95%",
             ha="center", va="top", fontsize=8.5, color="#52616C")
    fig.subplots_adjust(left=.075, right=.99, top=.85, bottom=.25, wspace=.15)
    names = []
    for ext in ("png", "pdf", "svg"):
        file = output / f"INTERVAL_COVERAGE_P4.{ext}"
        fig.savefig(file, dpi=180, bbox_inches="tight", facecolor="white")
        names.append(file.name)
    plt.close(fig)
    return names


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--output-dir", required=True, type=Path)
    args = ap.parse_args()
    config_path = args.config.resolve()
    freeze_path = config_path.parent / "CONFIG_FREEZE_RECEIPT.json"
    freeze = json.loads(freeze_path.read_text())
    if sha256(config_path) != freeze["config_sha256"] or sha256(Path(__file__)) != freeze["simulation_script_sha256"]:
        raise ValueError("Configuration or simulation code differs from the pre-execution freeze")
    implementation = Path(__file__).resolve().parent / "plan_and_analyse.py"
    if sha256(implementation) != freeze["reference_script_sha256"]:
        raise ValueError("P3 reference analysis differs from the frozen verified version")
    config = json.loads(config_path.read_text())
    if config["record_kind"] != "simulated":
        raise ValueError("Simulation provenance must be explicit")
    for scenario in config["scenarios"]:
        target(scenario)
        for arm in ("human", "ai"):
            for d, labor in scenario[arm]["profiles_minutes"]:
                if not (0 < d <= 80 and 0 <= labor - d <= 200 and labor <= 360):
                    raise ValueError("Profile violates the frozen duration envelope")
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (output / "RESULTS.json").exists():
        raise FileExistsError("Preserve the existing run; choose a new output directory for a replay")
    started = utc_now()
    check = crosscheck(config, implementation)
    write_json(output / "IMPLEMENTATION_CROSSCHECK.json", check)
    seed_sequences = np.random.SeedSequence(config["master_seed"]).spawn(len(config["scenarios"]) * len(config["n_per_arm"]))
    result = {"record_kind": "simulated", "schema_version": "P14-INTERVAL-SIM/1.0",
              "human_observations": 0, "empirical_workforce_findings": False,
              "configuration": config, "cells": []}
    cell_index = 0
    for scenario in config["scenarios"]:
        truth = target(scenario)
        for n in config["n_per_arm"]:
            seq = seed_sequences[cell_index]
            rng = np.random.default_rng(seq)
            reps = config["replications_per_cell"]
            dh, lh, counts_h = sample_population(rng, scenario["human"], n, reps)
            da, la, counts_a = sample_population(rng, scenario["ai"], n, reps)
            values = batch_estimates(dh, lh, da, la)
            cell = {"scenario_id": scenario["id"], "n_per_arm": n, "total_dyads": 2 * n,
                    "replications": reps, "seed_spawn_key": list(seq.spawn_key), "truth": truth,
                    "factor_bias": float(values["factor"].mean() - truth["F"]),
                    "factor_bias_monte_carlo_se": float(values["factor"].std(ddof=1) / math.sqrt(reps)),
                    "delta_bias": float(values["delta"].mean() - truth["Delta"]),
                    "delta_bias_monte_carlo_se": float(values["delta"].std(ddof=1) / math.sqrt(reps)),
                    "empirical_sd_delta": float(values["delta"].std(ddof=1)),
                    "mean_primary_estimated_se": float(values["primary_se"].mean()),
                    "nonfinite_point_estimates": int((~np.isfinite(values["delta"]) | ~np.isfinite(values["factor"])).sum()),
                    "primary": summarize_method(values, "primary", truth, reps),
                    "jackknife": summarize_method(values, "jackknife", truth, reps)}
            filename = f"REPLICATES_{scenario['id']}_n{n}.npz"
            np.savez_compressed(output / filename, counts_human=counts_h, counts_ai=counts_a, **values)
            cell["replicate_file"] = filename
            result["cells"].append(cell)
            cell_index += 1
    result["total_simulated_replications"] = sum(c["replications"] for c in result["cells"])
    result["total_interval_evaluations"] = 2 * result["total_simulated_replications"]
    write_json(output / "RESULTS.json", result)
    report(result, output / "SIMULATION_REPORT.md")
    figures = plot_results(result, output)
    finished = utc_now()
    outputs = [output / "RESULTS.json", output / "SIMULATION_REPORT.md", output / "IMPLEMENTATION_CROSSCHECK.json"]
    outputs += [output / c["replicate_file"] for c in result["cells"]] + [output / name for name in figures]
    receipt = {"record_kind": "simulated", "date": config["client_date"], "started_at_utc": started,
               "finished_at_utc": finished, "config_sha256": sha256(config_path),
               "simulation_script_sha256": sha256(Path(__file__)), "reference_script_sha256": sha256(implementation),
               "prior_checks_reused": {"count": 19, "hash_matched": True, "rerun": False},
               "pre_execution_freeze_receipt_sha256": sha256(freeze_path),
               "total_simulated_replications": result["total_simulated_replications"],
               "total_interval_evaluations": result["total_interval_evaluations"],
               "crosscheck": {k: v for k, v in check.items() if k != "checks"},
               "human_observations": 0, "human_protocol_changed": False,
               "versions": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy_version},
               "outputs": [{"file": p.name, "sha256": sha256(p), "bytes": p.stat().st_size} for p in outputs]}
    write_json(output / "EXECUTION_RECEIPT.json", receipt)
    print(json.dumps({"record_kind": "simulated", "cells": len(result["cells"]),
                      "replications": result["total_simulated_replications"], "crosscheck_matched": True,
                      "human_observations": 0}))


if __name__ == "__main__":
    main()
