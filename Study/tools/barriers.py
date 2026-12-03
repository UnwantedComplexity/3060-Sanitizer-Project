"""Reconcile two independent barrier reviews and freeze the RQ4 case draw."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import random
from statistics import median
import sys

from batch import ROOT, read, write
from analysis import stable_baseline, valid_arm

MODES = ("baseline", "asan", "ubsan")
CATEGORIES = ("build-configuration", "dependencies-environment", "test-discovery-execution")
LABELS = {
    **dict(zip(CATEGORIES, ("Build configuration", "Dependencies or environment", "Test discovery or execution"))),
    "none": "No integration barrier", "unresolved": "Unresolved",
}
SEED = 306004


def read_arms():
    cohort = read(ROOT / "inputs/cohort.json")
    results = {}
    arms = set()
    for key in cohort["selected"]:
        result = read(ROOT / "results" / key / "result.json")
        if result["state"] != "finished" or result["manifest"]["key"] != key:
            raise ValueError(f"Incomplete or mismatched run for {key}")
        results[key] = result
        arms.add((key, "baseline"))
        if stable_baseline(result["modes"]["baseline"]):
            arms.update((key, mode) for mode in MODES[1:])
    return results, arms


def review_rows(path):
    rows = {}
    for record in read(path):
        key = record["key"], record["mode"]
        attempts = record["recurring_attempts"]
        if (
            key in rows or record["category"] not in LABELS or not record["phase"].strip()
            or not record["reason"].strip() or not record["evidence"] or len(attempts) != len(set(attempts))
            or not isinstance(record["multipart"], bool) or not isinstance(record["diagnostic_only"], bool)
        ):
            raise ValueError(f"Invalid review row {key} in {path}")
        if record["category"] == "none" and attempts:
            raise ValueError(f"Unblocked arm has recurring attempts {key} in {path}")
        rows[key] = record
    return rows


def decision(record):
    classification = record["category"], record["phase"]
    if record["mode"] == "baseline":
        return classification
    return (*classification, len(record["recurring_attempts"]) >= 2, record["multipart"],
            record["diagnostic_only"])


def reconcile(arms, a, b, lead):
    if a.keys() != arms or b.keys() != arms:
        raise ValueError("Both reviewers must classify every attempted arm")
    disagreements = {key for key in arms if decision(a[key]) != decision(b[key])}
    if disagreements != lead.keys():
        raise ValueError(f"Expected adjudications for exactly {len(disagreements)} disagreements")
    rows = [lead[key] if key in disagreements else a[key] for key in sorted(arms)]
    agreement = {
        "paired_arms": len(arms),
        "category": sum(a[key]["category"] == b[key]["category"] for key in arms),
        "complete_decisions": len(arms) - len(disagreements),
        "adjudicated": len(disagreements),
        "by_mode": {
            mode: {
                "paired": sum(key[1] == mode for key in arms),
                "category": sum(key[1] == mode and a[key]["category"] == b[key]["category"] for key in arms),
                "complete_decisions": sum(key[1] == mode and key not in disagreements for key in arms),
            }
            for mode in MODES
        },
    }
    return rows, agreement


def measures(results, rows, agreement):
    counts = {mode: Counter(row["category"] for row in rows if row["mode"] == mode) for mode in MODES}
    stages = {mode: Counter(row["phase"] for row in rows if row["mode"] == mode
                           and row["category"] != "none") for mode in MODES}
    reliability = Counter()
    ratios = {mode: [] for mode in MODES[1:]}
    for result in results.values():
        modes = result["modes"]
        baseline = modes["baseline"]
        if not stable_baseline(baseline):
            continue
        baseline_time = median(run["duration_seconds"] for run in baseline["runs"])
        for mode in MODES[1:]:
            arm = modes[mode]
            if not valid_arm(arm, baseline):
                continue
            statuses = [run["status"] for run in arm["runs"]]
            if len(statuses) == 3 and all(status == "passed" for status in statuses):
                reliability[mode, "passed_three"] += 1
                if baseline_time:
                    ratios[mode].append(median(run["duration_seconds"] for run in arm["runs"]) / baseline_time)
            elif "passed" in statuses:
                reliability[mode, "mixed_pass"] += 1
    return {
        "review": agreement,
        "denominators": {mode: sum(counts[mode].values()) for mode in MODES},
        "categories": counts,
        "barrier_phases": stages,
        "diagnostic_only": {mode: sum(row["mode"] == mode and row["diagnostic_only"] for row in rows)
                            for mode in MODES},
        "reliability": {mode: {"all_three_pass": reliability[mode, "passed_three"],
                               "mixed_pass": reliability[mode, "mixed_pass"],
                               "paired_runtime_repositories": len(ratios[mode]),
                               "median_paired_runtime_ratio": median(ratios[mode]) if ratios[mode] else None}
                        for mode in MODES[1:]},
    }


def draw_cases(rows, results, seed):
    rng = random.Random(seed)
    pool = {}
    for row in rows:
        if (row["mode"] != "baseline" and row["category"] in CATEGORIES
                and len(row["recurring_attempts"]) >= 2):
            pool.setdefault(row["key"], []).append(row)
    candidates = [rng.choice(sorted(pool[key], key=lambda row: row["mode"])) for key in sorted(pool)]
    remaining = candidates[:]
    selected = []

    def choose(choices):
        case = rng.choice(choices)
        remaining.remove(case)
        selected.append(case)

    multipart = [row for row in remaining if row["multipart"]]
    if multipart:
        choose(multipart)
    for category in CATEGORIES:
        matching = [row for row in remaining if row["category"] == category]
        if matching and not any(row["category"] == category for row in selected):
            choose(matching)
    while remaining and len(selected) < 5:
        choose(remaining)
    return {
        "seed": seed,
        "qualifying_arms": [row for key in sorted(pool) for row in sorted(pool[key], key=lambda row: row["mode"])],
        "candidate_arms": [{"key": row["key"], "mode": row["mode"]} for row in candidates],
        "cases": [{**row, "repository": results[row["key"]]["repository"],
                   "commit": results[row["key"]]["commit"]} for row in selected],
        "trials_per_configuration": 3,
        "effort_budget_minutes_per_case": 120,
    }


def render(summary, selection):
    denominators = summary["denominators"]
    modes = ("Baseline", "ASan", "UBSan")
    table = []
    for category, label in LABELS.items():
        values = [summary["categories"][mode].get(category, 0) for mode in MODES]
        counts = [f"{n}/{denominators[mode]} ({n / denominators[mode]:.1%})" for n, mode in zip(values, MODES)]
        table.append("| " + " | ".join([label, *counts]) + " |")
    agreement = summary["review"]
    initial = agreement["initial_review"]
    lines = [
        "# RQ3 · Integration barriers",
        "",
        "The review classified the first evidenced barrier in each attempted arm. Baseline rates use all "
        f"{denominators['baseline']} admitted repositories. Each sanitizer uses the "
        f"{denominators['asan']} repositories that passed baseline. A failing suite can still execute "
        "successfully and report a sanitizer finding.",
        "",
        "| Primary classification | " + " | ".join(modes) + " |",
        "| --- | ---: | ---: | ---: |",
        *table, "",
        f"The two independent agent reviews initially agreed on "
        f"{initial['full_agreement']}/{initial['paired']} arms. They clarified how to code external "
        f"prerequisites and repeated phase time limits, then independently recoded the disputed arms. "
        f"Agreement reached {agreement['complete_decisions']}/{agreement['paired_arms']}. "
        "[Barrier ledger](barriers.csv) · [Recoding record](../inputs/rq3-review/recoding.json)",
        "",
        f"Sanitizer findings were the sole explanation for suite failure in "
        f"{summary['diagnostic_only']['asan']} ASan and {summary['diagnostic_only']['ubsan']} UBSan arms. "
        "The table counts those arms as having no integration barrier. "
        "[Counts by phase and agreement](rq3-summary.json)",
        "",
        "## Reliability and cost",
        "",
        "| Measure | ASan | UBSan |",
        "| --- | ---: | ---: |",
    ]
    for label, field in (("Passed all three comparable suites", "all_three_pass"),
                         ("Mixed results with at least one clean pass", "mixed_pass"),
                         ("Paired runtime median ratio to baseline", "median_paired_runtime_ratio")):
        stats = [summary["reliability"][mode][field] for mode in MODES[1:]]
        values = [f"{value:.2f}×" if value is not None else "—" for value in stats] if "ratio" in field else stats
        lines.append(f"| {label} | {values[0]} | {values[1]} |")
    lines.extend([
        "",
        "The runtime comparison uses the median of the repository-level ratios across identical suites "
        "that passed all three runs in both configurations. The ledger keeps diagnostic-only failures separate.",
        "",
        "## RQ4 case pool",
        "",
        f"The draw identified {len(selection['qualifying_arms'])} qualifying sanitizer arms and selected "
        f"{len(selection['cases'])} of {len(selection['candidate_arms'])} repositories using seed "
        f"{selection['seed']}. [Frozen case list](../inputs/rq4-cases.json) · "
        "[Selection protocol](../inputs/rq4-protocol.md)",
        "",
    ])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true", help="record the case draw before interventions")
    args = parser.parse_args(argv)
    review_dir = ROOT / "inputs/rq3-review"
    selection_path = ROOT / "inputs/rq4-cases.json"
    try:
        results, arms = read_arms()
        ledger, agreement = reconcile(arms, *(review_rows(review_dir / f"{name}.json") for name in
                                             ("reviewer-a", "reviewer-b", "adjudications")))
        summary = measures(results, ledger, agreement)
        agreement["initial_review"] = read(review_dir / "recoding.json")["initial"]
        selection = draw_cases(ledger, results, SEED)
        sha256 = hashlib.sha256(json.dumps(ledger, sort_keys=True).encode()).hexdigest()
        selection["ledger_sha256"] = sha256
        if args.freeze:
            from datetime import datetime, timezone
            with selection_path.open("x", encoding="utf-8") as file:
                json.dump({**selection, "frozen_at_utc": datetime.now(timezone.utc).isoformat()}, file,
                          indent=2, ensure_ascii=False)
                file.write("\n")
        frozen = read(selection_path)
        if not frozen or {k: v for k, v in frozen.items() if k != "frozen_at_utc"} != selection:
            raise ValueError("Current reconciled ledger differs from the frozen draw")
        report = ROOT / "report"
        write(report / "rq3-summary.json", summary)
        destination = report / "barriers.csv"
        temp = destination.with_suffix(".tmp")
        with temp.open("w", newline="", encoding="utf-8") as stream:
            fields = ("key", "repository", "commit", "mode", "category", "phase", "diagnostic_only",
                      "recurring_attempts", "multipart", "reason", "evidence")
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in ledger:
                result = results[row["key"]]
                writer.writerow({**row, "repository": result["repository"], "commit": result["commit"],
                                 "recurring_attempts": " | ".join(map(str, row["recurring_attempts"])),
                                 "evidence": " | ".join(row["evidence"])})
        temp.replace(destination)
        (report / "RQ3-BARRIERS.md").write_text(render(summary, frozen), encoding="utf-8")
        print(f"Reconciled {len(ledger)} arms and verified {len(selection['cases'])} frozen cases")
    except (OSError, KeyError, ValueError, TypeError) as error:
        print(f"RQ3 report failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
