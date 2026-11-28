#!/usr/bin/env python3
"""Reproduce the P4 exact accounting derivation and constructed examples."""
from __future__ import annotations

import datetime as dt
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence/p4/accounting_derivation"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    r, bh, ba = sp.symbols("R_prod b_H b_AI", positive=True)
    full = r * (1 + bh) / (1 + ba)
    difference = sp.factor(full - 1)
    expected = (r * (1 + bh) - 1 - ba) / (1 + ba)
    assert sp.simplify(difference - expected) == 0
    assert sp.simplify(full.subs(ba, r * (1 + bh) - 1) - 1) == 0
    rows = []
    for label, bai in (("Preserved advantage", 16), ("Parity", 64), ("Reversal", 112)):
        yh = yai = 12
        dh, dai, b_h = 120, 80, 24
        p_h = Fraction(yh * 60, dh + b_h)
        p_ai = Fraction(yai * 60, dai + bai)
        rprod = Fraction(yai, dai) / Fraction(yh, dh)
        rfull = p_ai / p_h
        f = Fraction(dai, dai + bai) / Fraction(dh, dh + b_h)
        assert rfull == rprod * f
        rows.append({"case": label, "Y_H": yh, "Y_AI": yai,
                     "D_H_minutes": dh, "D_AI_minutes": dai,
                     "B_H_minutes": b_h, "B_AI_minutes": bai,
                     "P_H_tasks_per_person_hour": str(p_h),
                     "P_AI_tasks_per_person_hour": str(p_ai),
                     "R_prod": str(rprod), "R_full": str(rfull), "F": str(f)})
    results = {
        "evidence_class": "symbolic accounting result and explicitly constructed aggregate examples",
        "human_observations": 0,
        "identity": "R_full = R_prod * (1+b_H)/(1+b_AI)",
        "factorized_difference": str(difference),
        "domain": "Y_H,Y_AI,D_H,D_AI > 0; B_H,B_AI >= 0; b_a=B_a/D_a",
        "parity_or_reversal": "For R_prod>1, R_full<=1 iff b_AI>=R_prod*(1+b_H)-1",
        "strict_reversal": "For R_prod>1, R_full<1 iff b_AI>R_prod*(1+b_H)-1",
        "proof": "Subtract one; denominator 1+b_AI is strictly positive. The sign is the sign of R_prod*(1+b_H)-1-b_AI.",
        "symbolic_checks_passed": ["factorized difference identity", "equality at threshold"],
        "constructed_examples": rows,
    }
    target = OUT / "RESULTS.json"
    target.write_text(json.dumps(results, indent=2) + "\n")
    receipt = {
        "executed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "tools/p4_accounting_derivation.py",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "sympy_version": sp.__version__,
        "result": str(target.relative_to(ROOT)),
        "result_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "human_observations": 0,
        "symbolic_checks": 2,
        "constructed_aggregate_examples": 3,
        "all_passed": True,
    }
    (OUT / "EXECUTION_RECEIPT.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
