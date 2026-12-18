<!-- CURRENT-PUBLICATION-STATUS-START -->

## Current Publication Status

**LEAP Paper 14 — R47.2**

**Title:** Literate Programming–Based AI Productivity Assessment:
Code Rework in Software Development and Verification in Business
Document Preparation

- Journal: Information and Software Technology (Elsevier)
- Article type: Research paper
- Transfer confirmed: 16 December 2026
- Previous manuscript ID: INFOSYS-D-26-01373
- Status: Transferred; editorial-office changes approved
- Current manuscript revision: R47.2
- References: 36
- Target-journal references: 9
- Reviewer evidence: 340 checksum-verified files
- Research code: Available through this GitHub repository
- Harvard Dataverse: Publication pending
- Reserved DOI: 10.7910/DVN/7ZKBKJ (not yet publicly active)

<!-- CURRENT-PUBLICATION-STATUS-END -->

# Measuring Generative AI Productivity After Verification and Rework: A Contribution-Level Approach

This repository contains the analysis code for a contribution-level accounting method. It reproduces constructed work-record checks, two frozen simulation screens, an earlier AI-agent baseline and a matched producer-only versus producer–reviewer experiment. Each evidence component retains its original provenance.

## Research data availability

> **Dataset under review before publication.** The Harvard Dataverse record is an unpublished draft. The reserved DOI `10.7910/DVN/7ZKBKJ` will become active when the dataset is published.

The [analysis code](./tools/) is public. Reproducing the analyses below also requires `Paper14_Research_Data.zip`, which is pending release.

## Setup

Use Python 3.12 or 3.13 and a working copy of the [code repository](https://github.com/Meshaal-Mouawad/LEAP-Paper14-Workforce-Productivity). Once the dataset is published, download `Paper14_Research_Data.zip` to the repository root. Run the following commands to extract the data and install the pinned dependencies.

```sh
python -m zipfile -e Paper14_Research_Data.zip .
python -m pip install -r requirements.txt
```

Read `README_DATA.md` for file roles and evidence classes. The data archive supplies the `evidence/`, `experiment/`, `fixtures/`, `protocol/` and `tasks/` data and the matched audit views. On a system with `sha256sum`, `sha256sum -c SHA256SUMS_DATA.txt` checks the extracted data files.

## Verify saved evidence

```sh
python -m unittest discover -s tools -p 'test_reconcile_worklog.py'
python -m unittest discover -s tools -p 'test_plan_and_analyse.py'
python tools/p8_verify_frozen_results.py .
python tools/verify_stat01_saved_results.py
python tools/verify_agent_evidence.py
python experiment/scripts/verify_replay.py
```

S1 covers the accounting examples, 90,000 simulated experiments and 180,000 interval endpoints. S3 covers the additional interval screen, which includes the original draws and evaluates five methods over 280,000 simulated experiments. S4 checks the earlier AI-agent run, including acceptance, critical quality, grade agreement and elapsed model invocation durations. S5 replays the observed agent responses and timing receipts for 24 paired cases and a separate 12-case diagnostic. The S5 replay uses only the Python standard library and makes zero model calls.

## Replay and prospective instruments

`README_S1.md`, `README_S3.md` and `README_S5.md` give full replay commands. Send replay outputs to new directories. `README_S2.md` describes the prospective instruments and the separately held original grading references. The constructed intake exercise uses those references. The S5 reference keys apply to the separate completed experiments and are included with the data. The paired HTML audit views open locally, and the optional browser check requires Python Playwright and a local Chromium executable. Its README gives the command.

See `CITATION.cff` for the study title and author. Cite the dataset using the reserved DOI after publication.

## Manuscript submission

**Title:** Measuring Generative AI Productivity After
Verification and Rework: A Contribution-Level Approach

- Journal: International Journal of Information Management
- Publisher: Elsevier
- Article type: Research Methods Articles
- Submitted: 28 November 2026, 22:37 AST
- Manuscript version: v1.8
- Status: Submitted
- [Research data](#research-data-availability) — under review, publication pending.


## Publication Status

- Final revision: R45
- Journal: Information Systems (Elsevier)
- Article type: Research paper
- Submitted: 13 December 2026, 19:39 AST
- Status: Submitted
- Research evidence: 340 checksum-verified files
- [Research data](#research-data-availability) — under review, publication pending.

### Manuscript Title

Literate Programming–Based AI Productivity Assessment:
Code Rework in Software Development and Verification
in Business Document Preparation
