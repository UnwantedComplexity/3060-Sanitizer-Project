# Diagnostic review guide (RQ2)

This guide defines the independent review of the corrected run. The generated report records the review coverage and agreement supplied by the team.

## Unit of review

The unit is a **diagnostic group**: the same sanitizer kind (`asan`, `lsan`, `ubsan`), the same error type/category, and the same first project source location, observed with a compatible test name and stack context. Incidental differences such as temporary build paths, PIDs, addresses, or allocation sizes are ignored when grouping.

The [review index](../report/diagnostic-groups.json) identifies each group and links its repository result. Search that result for the index's `signature` to find the matching initial and confirmation entries. Each entry records the affected test, source location, and raw log line.

## Required evidence

For every group the reviewers read, at minimum:

1. the raw CTest log (`test-N.log`) around every reported occurrence,
2. the JUnit record for the affected test,
3. the cited project source/test file at the pinned commit,
4. the confirmation run log, when the runner produced one (fresh build, one rerun),
5. project documentation, comments, sanitizer suppressions, or test intent where relevant.

Missing or ambiguous evidence is recorded as `unresolved` with the specific gap noted; it is never silently promoted to `unintended`.

## Classifications

| Classification | Meaning |
| --- | --- |
| `documented` | Project source, comments, documentation, or configuration explicitly acknowledges the behaviour (e.g. an intentional non-freed allocation, a documented leak, a known-benign report, a suppression). Cite the source. |
| `deliberate-negative` | The test intentionally triggers the reported behaviour as part of a negative/error-path test (e.g. a test that provokes a leak or undefined operation to check error handling). Cite the test. |
| `unintended` | The diagnostic points at project code or a project test and no documentation, suppression, or test intent explains it. It must be corroborated by a source location and, for the RQ2 count, by recurrence in the fresh-build confirmation run. |
| `dependency` | The first relevant frame/object belongs to a third-party dependency, system library, or toolchain component rather than project code. |
| `test-artifact` | The report is produced by the harness/environment rather than the program under test (e.g. a sanitizer runtime interaction with CTest, a sandbox restriction, a resource limit). |
| `unresolved` | Evidence is missing, contradictory, or ambiguous after review. Retained and reported separately. |

`unintended` findings that are only intermittent (1–2 of 3 initial runs) are still counted when the fresh-build confirmation run reproduces the same signature; their initial frequency is reported separately as intermittent. A report that the confirmation run does not reproduce remains visible as an unconfirmed report and is not counted as confirmed.

## Independence and agreement

Two reviewers classify each group independently, without seeing the other's decision. Each writes the current `group_id`, `reviewer`, `classification`, and `reason` into a separate JSON list, including evidence references in the reason. The lists are supplied to `study.py report` with `--reviews-a` and `--reviews-b`. The lead computes exact agreement for the classification decision per group, reconciles, and adjudicates disagreements with the raw logs. If agreement for a decision type falls below 80% or reviewers repeatedly disagree on the same category, the rule above is clarified and the affected records are independently recoded. Unresolved disagreements stay `unresolved` and are reported. The report describes this process as it actually occurred, including the measured agreement and any recoding.

## Mapping to RQ2 counts

- Denominator 1: admitted repositories whose baseline suite passed completely in all three runs (baseline-passing).
- Denominator 2: admitted repositories that reached valid instrumented execution for the sanitizer (instrumentation verified, inventory equivalent, at least one instrumented run executed) regardless of test outcome.
- Numerator: repositories with at least one `unintended` group whose signature recurred in the fresh-build confirmation run.
- Also reported: documented, deliberate-negative, dependency, test-artifact, unconfirmed, and unresolved groups, and the per-category breakdown of unintended groups.
