#!/usr/bin/env python3
"""Verify the constructed offline audit prototype in a local Chromium browser.

This creates technical test receipts and screenshots, never human observations.
Requires Python Playwright and an explicitly supplied local Chromium executable.
"""
from __future__ import annotations
import argparse
import base64
import copy
import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_audit_prototype import build, prepare
from playwright.sync_api import sync_playwright


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def payload(path):
    return json.loads(re.search(r'<script id="audit-data" type="application/json">(.*?)</script>', Path(path).read_text(), re.S).group(1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path, required=True)
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)
    checks = []

    def check(name, value, details=None):
        assert value, name
        checks.append({"name": name, "status": "passed", **({"details": details} if details else {})})

    rawpath = ROOT / "fixtures/constructed_two_arm.json"
    original_hash = sha(rawpath)
    original = json.loads(rawpath.read_text())
    a, b = [payload(HERE / (view + ".html")) for view in ["conventional", "linked"]]
    common_a, common_b = [dict(p) for p in [a, b]]
    common_a.pop("view"); common_b.pop("view")
    check("identical_complete_common_payload", common_a == common_b)
    expected = copy.deepcopy(original)
    for task in expected["tasks"]:
        task.pop("quality_pass"); task.pop("quality_evidence_ref")
    check("all_operational_fields_preserved", a["canonical_facts"] == expected)
    check("independent_reference_answers_absent", not a["reference_labor_totals_embedded"] and not a["validation"]["outcome_totals_exposed"] and all("quality_pass" not in t and "quality_evidence_ref" not in t for t in a["canonical_facts"]["tasks"]))
    for source in a["source_files"]:
        check("source_bytes_" + source["source_id"], hashlib.sha256(base64.b64decode(source["base64"])).hexdigest() == source["sha256"] == sha(ROOT / "fixtures" / source["name"]))
    htmls = [(HERE / (view + ".html")).read_text() for view in ["conventional", "linked"]]
    check("identical_common_code_style_and_markup", re.sub(r'(<script id="audit-data".*?>).*?(</script>)', r'\1PAYLOAD\2', htmls[0], flags=re.S).replace('prototype - conventional', 'prototype - FORMAT') == re.sub(r'(<script id="audit-data".*?>).*?(</script>)', r'\1PAYLOAD\2', htmls[1], flags=re.S).replace('prototype - linked', 'prototype - FORMAT'))
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        build(rawpath, ROOT / "fixtures", temp / "rebuild")
        check("deterministic_rebuild", all(sha(HERE / name) == sha(temp / "rebuild" / name) for name in ["conventional.html", "linked.html", "BUILD_RECEIPT.json"]))
        for name in ["fixture_source.txt", "fixture_output.txt"]:
            shutil.copy(ROOT / "fixtures" / name, temp / name)
        sentinel = b"CONSTRUCTED INDEPENDENT QUALITY REFERENCE: WITHHOLD THIS SENTINEL\n"
        (temp / "withheld.txt").write_bytes(sentinel)
        variant = copy.deepcopy(original)
        variant["evidence_sources"].append({"source_id": "QTEST", "kind": "constructed_reference", "relative_path": "withheld.txt", "sha256": hashlib.sha256(sentinel).hexdigest()})
        variant["tasks"][0]["quality_pass"] = True
        variant["tasks"][0]["quality_evidence_ref"] = "QTEST"
        (temp / "record.json").write_text(json.dumps(variant))
        redacted = prepare(temp / "record.json", temp)
        check("reference_source_withheld_equally", "QTEST" in redacted["withheld_source_ids"] and all(x["source_id"] != "QTEST" for x in redacted["source_files"]) and all(x["source_id"] != "QTEST" for x in redacted["canonical_facts"]["evidence_sources"]) and all("quality_pass" not in t for t in redacted["canonical_facts"]["tasks"]))
        try:
            prepare(rawpath, ROOT / "fixtures", ["E1"])
        except ValueError as error:
            check("operational_reference_conflict_rejected", "referenced operationally" in str(error))
        else:
            raise AssertionError("Operational reference conflict was accepted")
        variant["record_kind"] = "human_observation"
        (temp / "record.json").write_text(json.dumps(variant))
        try:
            prepare(temp / "record.json", temp)
        except ValueError as error:
            check("human_record_input_rejected", "constructed_test" in str(error))
        else:
            raise AssertionError("Human record was accepted by the constructed prototype builder")

    screenshot_records = []
    browser_errors, remote_requests = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(args.browser), headless=True, args=["--no-sandbox"])
        browser_version = browser.version
        for view in ["conventional", "linked"]:
            page = browser.new_page(viewport={"width": 1440, "height": 1100}, device_scale_factor=1, accept_downloads=True)
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("request", lambda request: remote_requests.append(request.url) if request.url.startswith(("http:", "https:")) else None)
            page.route("http://**/*", lambda route: route.abort())
            page.route("https://**/*", lambda route: route.abort())
            page.clock.install(time=datetime.datetime(2026, 11, 26, 12, tzinfo=datetime.timezone.utc))
            page.goto((HERE / (view + ".html")).as_uri())
            page.clock.pause_at(datetime.datetime(2026, 11, 26, 12, 0, 1, tzinfo=datetime.timezone.utc))
            check(view + ": fixed_view", page.locator("#linkedPanel").is_visible() == (view == "linked") and page.locator("#labor").is_disabled())
            check(view + ": totals_blank_by_default", page.locator("#sumResult").inner_text() == "" and page.locator("#calcResult").inner_text() == "" and page.locator("#labor").input_value() == "")
            check(view + ": runtime_facts_equal", page.evaluate("P14Audit.facts()") == expected)
            for table in ["tasks", "actors", "dyads", "versions", "intervals", "acceptance_decisions", "capture_gaps", "latencies", "evidence_sources"]:
                page.locator('[data-table="' + table + '"]').click()
                keys = set(k for row in expected[table] for k in row)
                headers = set(page.locator("#tableWrap th[data-sort]").evaluate_all("els=>els.map(e=>e.dataset.sort)"))
                check(view + ": all_keys_" + table, keys == headers and page.locator("#tableWrap tbody tr").count() == len(expected[table]))
            page.locator('[data-table="tasks"]').click()
            page.locator("#search").fill("T2"); page.locator("#column").select_option("task_id"); page.locator("#matchMode").select_option("exact")
            check(view + ": search_and_column_filter", page.locator("#tableWrap tbody tr").count() == 1)
            page.locator("[data-detail]").first.click()
            check(view + ": full_record_inspection", json.loads(page.locator("#detail").inner_text()) == expected["tasks"][1])
            page.locator("#clearFilter").click()
            page.locator('[data-sort="task_id"]').click(); page.locator('[data-sort="task_id"]').click()
            check(view + ": descending_sort", page.locator("#tableWrap tbody tr").first.locator("td").nth(1).inner_text() == "T2")
            page.locator('[data-table="intervals"]').click()
            page.locator('[data-select="I1"]').check(); page.locator('[data-select="I2"]').check()
            page.locator("#sumSelected").click()
            selected_duration = sum(row["end_ms"] - row["start_ms"] for row in expected["intervals"] if row["interval_id"] in ["I1", "I2"])
            check(view + ": user_requested_duration_sum", page.locator("#sumResult").inner_text() == str(selected_duration) + " ms · 2 selected")
            page.locator("#expression").fill("(120000 + 60000) / 60000"); page.locator("#calculate").click()
            check(view + ": common_calculator", page.locator("#calcResult").inner_text() == "3")
            page.locator("#expression").fill("alert(1)"); page.locator("#calculate").click()
            check(view + ": calculator_rejects_non_arithmetic", "arithmetic operators only" in page.locator("#calcResult").inner_text())
            page.locator("#sources button").first.click()
            check(view + ": source_preview", "Constructed worklog fixture. No human observations." in page.locator("#detail").inner_text())
            with page.expect_download() as download:
                page.locator("#downloadSource").click()
            check(view + ": source_download", sha(download.value.path()) == a["source_files"][0]["sha256"])
            with page.expect_download() as download:
                page.locator("#downloadFacts").click()
            check(view + ": complete_facts_download", json.loads(Path(download.value.path()).read_text()) == expected)
            page.locator("#showValidation").click()
            check(view + ": validation_access", json.loads(page.locator("#detail").inner_text()) == a["validation"])
            if view == "linked":
                page.locator('[data-route="intervals"]').click()
                check("linked: exact_task_navigation", page.locator("#matchMode").input_value() == "exact" and page.locator("#tableWrap tbody tr").count() == 8)
                page.locator('[data-version-route="V1:versions"]').click()
                check("linked: version_record_navigation", page.locator("#tableWrap tbody tr").count() == 1)
                page.locator('[data-version-route="V1:acceptance_decisions"]').click()
                check("linked: version_decision_navigation", page.locator("#tableWrap tbody tr").count() == 1)
                page.locator('[data-version-route="V1:intervals"]').click()
                check("linked: version_interval_navigation", page.locator("#tableWrap tbody tr").count() == sum("V1" in row["version_ids"] for row in expected["intervals"]))
                check("linked: exact_id_not_prefix_match", page.evaluate("exactValue([{task_id:'T10'}],'t1')===false && exactValue([{task_id:'T1'}],'t1')===true"))
            page.locator("#start").click()
            check(view + ": case_and_auditor_locked", page.locator("#caseSelect").is_disabled() and page.locator("#auditor").is_disabled() and page.locator("#start").is_disabled())
            partial = page.evaluate("P14Audit.exportResponses().active_case_unsubmitted")
            check(view + ": partial_export_identified", partial["auditor_id"] == "DEMO-AUDITOR" and partial["arm"] == view and partial["case_id"] == "T1" and partial["status"] == "in_progress" and partial["cap_ms"] == 600000 and partial["missing_flags"]["labor"] and partial["missing_flags"]["acceptance"])
            page.locator("#labor").fill("123456"); page.locator("#accepted").select_option("1"); page.locator("#version").fill("V1"); page.locator("#stage").fill("[]")
            page.locator("#submit").click()
            check(view + ": malformed_optional_json_rejected", "object of nonnegative integer" in page.locator("#formMessage").inner_text() and not page.locator("#labor").is_disabled())
            page.locator("#stage").fill('{"D":123456}'); page.locator("#role").fill('{"producer":123456}'); page.locator("#evidence").fill("E1, I1"); page.locator("#notes").fill("CONSTRUCTED BROWSER TEST RESPONSE")
            page.clock.run_for(1234)
            check(view + ": timer_countdown", page.locator("#timer").inner_text() == "09:59")
            page.locator("#submit").click()
            first = page.evaluate("P14Audit.exportResponses().case_responses[0]")
            check(view + ": completed_response_timing", first["elapsed_ms"] == 1234 and first["status"] == "completed" and first["completed"] and not first["timed_out"])
            check(view + ": completed_response_fields", first["arm"] == view and first["labor_ms"] == 123456 and first["accepted_output"] == 1 and first["accepted_version_id"] == "V1" and not any(first["missing_flags"].values()) and first["evidence_ids"] == ["E1", "I1"])
            page.locator("#start").click()
            check(view + ": duplicate_case_refused", "already has a saved response" in page.locator("#formMessage").inner_text())
            page.locator("#caseSelect").select_option("T2"); page.locator("#start").click()
            page.locator("#accepted").select_option("1"); page.locator("#stage").fill("[]")
            page.clock.fast_forward(600001)
            second = page.evaluate("P14Audit.exportResponses().case_responses[1]")
            check(view + ": cap_and_missing_flags", second["elapsed_ms"] == second["cap_ms"] == 600000 and second["status"] == "timed_out" and second["timed_out"] and not second["completed"] and second["labor_ms"] is None and second["missing_flags"] == {"labor": True, "acceptance": False, "accepted_version": True} and bool(second["validation_errors"]))
            page.evaluate("document.getElementById('labor').value='999';document.getElementById('labor').dispatchEvent(new Event('input'))")
            check(view + ": cap_freezes_saved_draft", page.evaluate("P14Audit.exportResponses().case_responses[1]") == second and page.locator("#labor").is_disabled())
            with page.expect_download() as download:
                page.locator("#exportResponses").click()
            exported = json.loads(Path(download.value.path()).read_text())
            check(view + ": response_json_download", exported["assigned_view"] == view and exported["prototype"] and exported["record_kind"] == "constructed_test" and len(exported["case_responses"]) == 2 and not exported["contains_independent_reference_answers"] and exported["active_case_unsubmitted"] is None)
            # Reopen a clean page for review screenshots; simulated responses remain test-only.
            page.goto((HERE / (view + ".html")).as_uri())
            for name, width, height in [("desktop", 1440, 1100), ("mobile", 390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                check(view + ": " + name + "_no_page_overflow", page.evaluate("document.documentElement.scrollWidth<=window.innerWidth"))
                path = args.screenshots / (view + "_" + name + ".png")
                page.screenshot(path=str(path), full_page=True)
                screenshot_records.append({"view": view, "viewport": {"width": width, "height": height}, "path": str(path), "sha256": sha(path)})
            page.close()
        browser.close()
    check("zero_browser_runtime_errors", browser_errors == [])
    check("zero_external_network_requests", remote_requests == [])
    check("source_record_unchanged", sha(rawpath) == original_hash)
    receipt = {
        "artifact": "LEAP Paper14 P4 offline audit prototype technical verification",
        "record_kind": "constructed_test",
        "status": "passed",
        "verified_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "human_observations": 0,
        "performance_claim": None,
        "cases_in_demo": 2,
        "formats": ["conventional", "linked"],
        "check_count": len(checks),
        "checks": checks,
        "browser": {"engine": "Chromium", "version": browser_version, "executable": str(args.browser), "playwright_python": importlib.metadata.version("playwright")},
        "visual_review": {"status": "screenshots_generated_for_review", "screenshots": screenshot_records},
        "input_sha256": original_hash,
        "common_payload_sha256": json.loads((HERE / "BUILD_RECEIPT.json").read_text())["common_payload_sha256"],
        "files": [{"path": str(path.relative_to(ROOT)), "sha256": sha(path)} for path in [ROOT / "tools/build_audit_prototype.py", HERE / "conventional.html", HERE / "linked.html", HERE / "BUILD_RECEIPT.json", Path(__file__)]],
        "commands": [
            "python3 tools/build_audit_prototype.py fixtures/constructed_two_arm.json --evidence-root fixtures --output-dir instruments/audit_prototype",
            "python3 instruments/audit_prototype/verify_prototype.py --browser " + str(args.browser) + " --screenshots " + str(args.screenshots)
        ],
        "scope": "Deterministic information equivalence and local browser functionality of a constructed prototype.",
        "deployment_inputs_remaining": [
            "Freeze the actual balanced eight-case audit portfolio and independent reference annotations under VALIDATION_PROTOCOL section 8.",
            "Prepare an auditor-visible record projection and source files that exclude independent research answers; pass the same projection to both views.",
            "Review and version a deployment builder for observed records; this builder deliberately accepts constructed_test only.",
            "Freeze auditor assignment, equal training, designated workstation/browser, case order, collection/export procedures and a pause/closed-tab policy before actual data collection.",
            "Run the complete frozen audit cases and a short usability pilot on the deployment environment before recruiting the main auditor sample."
        ],
        "limitations": [
            "The two-case demonstration and automated browser responses are constructed technical tests.",
            "Response data are held in page memory until exported; closing/reloading the page clears them.",
            "Only one local Chromium build and two viewport widths were verified; no human usability or audit performance was measured.",
            "Reference answers are excluded from both auditor files; access control between assigned formats and participant allocation is external to this offline prototype."
        ]
    }
    destination = ROOT / "verification/AUDIT_PROTOTYPE_P4.json"
    destination.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"status": receipt["status"], "checks": len(checks), "browser": browser_version, "receipt": str(destination)}, indent=2))


if __name__ == "__main__":
    main()
