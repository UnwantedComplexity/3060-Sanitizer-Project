#!/usr/bin/env python3
"""Generate the study report from the frozen draw, review ledgers, and recorded runs.

Review inputs are JSON lists. Each row names a `group_id`, `reviewer`,
`classification`, and `reason`. Independent decisions use --reviews-a and
--reviews-b. An optional --adjudications file resolves disagreements.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import sys


STUDY = Path(__file__).resolve().parents[1]
RQ2_REVIEWS = STUDY / "inputs" / "rq2-review"
SANITIZERS = ("asan", "ubsan")
CLASSIFICATIONS = {
    "unintended", "documented", "deliberate-negative", "dependency",
    "test-artifact", "unresolved",
}
CI_STATUSES = {"configured", "absent", "uncertain"}


def read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def write_file(path, text):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def load_cohort(path):
    cohort = read_json(path)
    keys = cohort["selected"]
    if not isinstance(keys, list) or not all(
        isinstance(key, str) and re.fullmatch(r"[\w.-]+", key) and key not in {".", ".."}
        for key in keys
    ):
        raise ValueError("Cohort must list repository keys")
    if len(keys) != len(set(keys)):
        raise ValueError("Cohort contains duplicate repository keys")
    return cohort


def ci_status(manifest, mode):
    ci = manifest.get("ci", {})
    block = ci.get(mode, {})
    if block.get("status") == "configured" and any(
        isinstance(entry, dict) and entry.get("build") and entry.get("test")
        for entry in block.get("evidence", [])
    ):
        return "configured"
    if block.get("status") == "absent" and ci.get("workflow_files"):
        return "absent"
    return "uncertain"


def load_ci_reviews(*paths):
    reviews = {}
    for path in paths:
        if not path.is_file():
            continue
        for review in read_json(path):
            if review["status"] not in CI_STATUSES or not review["reason"].strip() or not review["evidence"]:
                raise ValueError(f"Incomplete CI evidence for {review['key']}")
            for mode in review["sanitizers"]:
                key = (review["key"], review["commit"], mode)
                if mode not in SANITIZERS or key in reviews:
                    raise ValueError(f"Invalid or duplicate CI review key {key} in {path}")
                reviews[key] = review
    return reviews


def matched_identity(result, manifest):
    return (
        result.get("commit") == manifest["commit"]
        and result.get("repository") == manifest["repository"]
        and result.get("manifest", {}).get("key") == manifest["key"]
    )


def verified_arm(arm):
    return (
        arm.get("instrumentation", {}).get("verified") is True
        and arm.get("inventory", {}).get("tests", 0) > 0
        and arm.get("status") in {"passed", "failed"}
    )


def run_executed(run):
    counts = run.get("counts", {})
    return (counts.get("passed") or 0) + (counts.get("failed") or 0) > 0


def matching_dependencies(arm, baseline):
    field = "fetched_git_revisions"
    return field not in arm or field not in baseline or arm[field] == baseline[field]


def stable_baseline(arm):
    runs = arm.get("runs", [])
    return (
        verified_arm(arm)
        and arm.get("status") == "passed"
        and len(runs) == 3
        and all(run.get("status") == "passed" and run.get("counts", {}).get("complete") is True for run in runs)
        and bool(arm.get("normalized_inventory"))
    )


def valid_arm(arm, baseline):
    return (
        verified_arm(arm)
        and matching_dependencies(arm, baseline)
        and arm.get("normalized_inventory") == baseline["normalized_inventory"]
        and any(run_executed(run) for run in arm.get("runs", []))
    )


def diagnostic_groups(row, mode, arm, baseline):
    observed = {}
    missing_signature = 0
    for index, run in enumerate(arm.get("runs", []), start=1):
        if not run_executed(run):
            continue
        for diagnostic in run.get("diagnostics", []):
            signature = diagnostic.get("signature")
            if not signature:
                missing_signature += 1
                continue
            group = observed.setdefault(signature, {
                "kind": diagnostic["kind"], "category": diagnostic["category"], "initial_runs": set(),
            })
            group["initial_runs"].add(index)

    confirmation = arm.get("confirmation", {})
    repeated = set()
    confirmation_runs = confirmation.get("runs", [])
    if (
        verified_arm(confirmation)
        and matching_dependencies(confirmation, baseline)
        and confirmation["inventory"]["tests"] == arm["inventory"]["tests"]
        and confirmation.get("normalized_inventory", baseline["normalized_inventory"]) == baseline["normalized_inventory"]
        and len(confirmation_runs) == 1
        and run_executed(confirmation_runs[0])
    ):
        repeated.update(diagnostic.get("signature") for diagnostic in confirmation_runs[0].get("diagnostics", []))

    groups = []
    for signature, group in observed.items():
        fingerprint = [row["repository"], row["commit"], mode, signature]
        groups.append({
            "group_id": hashlib.sha256(json.dumps(fingerprint).encode()).hexdigest(),
            "signature": signature,
            "repository": row["repository"], "commit": row["commit"], "mode": mode,
            "result": row["result"], "kind": group["kind"], "category": group["category"],
            "initial_runs": sorted(group["initial_runs"]), "confirmed": signature in repeated,
        })
    return groups, missing_signature


def collect(key, manifests, results, output, ci_reviews=None, image_digest=None, recipes=None):
    path = manifests / f"{key}.json"
    manifest = read_json(path)
    if manifest.get("key") != key or not re.fullmatch(r"[0-9a-f]{40}", manifest.get("commit", "")):
        raise ValueError(f"Invalid pinned manifest at {path}")
    if manifest.get("eligibility", {}).get("status") != "eligible":
        raise ValueError(f"Cohort key {key} is unqualified")
    result_path = results / key / "result.json"
    controller_path = result_path.with_name("controller.json")
    row = {
        "key": key, "repository": manifest["repository"], "commit": manifest["commit"],
        "manifest": os.path.relpath(path, output), "run_state": "pending", "result": "",
        "asan_ci": ci_status(manifest, "asan"), "ubsan_ci": ci_status(manifest, "ubsan"),
        "baseline_status": "not_run", "baseline_barrier": "", "baseline_passed": False,
        "asan_status": "not_run", "ubsan_status": "not_run",
        "asan_executed": False, "ubsan_executed": False,
        "confirmed_groups": 0, "confirmed_unintended_groups": 0, "confirmed_unresolved_groups": 0,
        "signatureless_occurrences": 0, "diagnostic_pending_review": False,
        "dependency_deviation": False,
    }
    for mode in SANITIZERS:
        review = (ci_reviews or {}).get((key, manifest["commit"], mode))
        row[f"{mode}_ci_reviewed"] = review is not None
        if review is not None:
            row[f"{mode}_ci"] = review["status"]
    if controller_path.is_file() and read_json(controller_path).get("state") == "failed":
        row["run_state"] = "orchestration_failed"
    if not result_path.is_file():
        return row, []
    result = read_json(result_path)
    row["result"] = os.path.relpath(result_path, output)
    if not matched_identity(result, manifest):
        row["run_state"] = "identity_mismatch"
        return row, []
    captured = result["manifest"]
    if (
        any(captured.get(field) != manifest.get(field) for field in ("source_dir", "cmake_args"))
        or (image_digest and result.get("settings", {}).get("image_digest") != image_digest)
        or (recipes is not None and captured.get("recipe") != recipes.get(manifest["repository"]))
    ):
        row["run_state"] = "configuration_changed"
        return row, []
    if result.get("state") != "finished":
        return row, []
    row["run_state"] = "finished"
    modes = result.get("modes", {})
    baseline = modes.get("baseline", {})
    row["baseline_status"] = baseline.get("status", "not_run")
    row["baseline_barrier"] = {
        "failed": "test",
        "instrumentation_unverified": "instrumentation",
    }.get(row["baseline_status"], baseline.get("barrier_phase", ""))
    row["baseline_passed"] = stable_baseline(baseline)
    if not row["baseline_passed"]:
        return row, []

    groups = []
    for mode in SANITIZERS:
        arm = modes.get(mode, {})
        row[f"{mode}_status"] = arm.get("status", "not_run")
        if not matching_dependencies(arm, baseline):
            row["dependency_deviation"] = True
        row[f"{mode}_executed"] = valid_arm(arm, baseline)
        if row[f"{mode}_executed"]:
            mode_groups, unmatched = diagnostic_groups(row, mode, arm, baseline)
            groups.extend(mode_groups)
            row["signatureless_occurrences"] += unmatched
    row["confirmed_groups"] = sum(group["confirmed"] for group in groups)
    return row, groups


def load_reviews(path, groups):
    reviews = {}
    if path is None:
        return reviews
    records = read_json(path)
    if not isinstance(records, list):
        raise ValueError(f"Expected a list of review rows in {path}")
    for review in records:
        group_id = review["group_id"]
        if group_id not in groups or group_id in reviews:
            raise ValueError(f"Unknown or duplicate group {group_id} in {path}")
        if review["classification"] not in CLASSIFICATIONS or not (
            review["reviewer"].strip() and review["reason"].strip()
        ):
            raise ValueError(f"Missing classification, reviewer name, or reason for {group_id} in {path}")
        reviews[group_id] = review
    return reviews


def reconcile(groups, first, second, adjudications):
    paired = first.keys() & second.keys()
    if any(first[key]["reviewer"].strip().casefold() == second[key]["reviewer"].strip().casefold() for key in paired):
        raise ValueError("The two independent reviewers must be distinct")
    agreed = {key for key in paired if first[key]["classification"] == second[key]["classification"]}
    disagreements = paired - agreed
    if adjudications.keys() - disagreements:
        raise ValueError("Adjudications require two disagreeing reviewer decisions")
    for key, decision in adjudications.items():
        reviewers = {review[key]["reviewer"].strip().casefold() for review in (first, second)}
        if decision["reviewer"].strip().casefold() in reviewers:
            raise ValueError("The adjudicator must be distinct from the two reviewers")
    # The methodology calls for recoding if agreement is below 80 percent.
    sufficient_agreement = bool(paired) and 5 * len(agreed) >= 4 * len(paired)
    for group in groups:
        key = group["group_id"]
        if sufficient_agreement:
            decision = first[key] if key in agreed else adjudications.get(key, {})
        else:
            decision = {}
        group["classification"] = decision.get("classification", "pending_review")
    return {"paired": len(paired), "agreed": len(agreed), "adjudicated": len(adjudications),
            "recoding_needed": bool(paired) and not sufficient_agreement}


def category_family(group):
    category = group["category"]
    if group["kind"] == "ubsan":
        if category.startswith("call to function ") and "incorrect function type" in category:
            category = "incompatible indirect call"
        elif "outside the range of representable values" in category:
            category = "floating-point conversion out of range"
    return group["kind"], category.rstrip(":").removesuffix(" of")


def summarize(cohort, rows, groups, reviews):
    confirmed_by_repository = defaultdict(list)
    for group in groups:
        if group["confirmed"]:
            confirmed_by_repository[group["repository"]].append(group)
    for row in rows:
        confirmed = confirmed_by_repository[row["repository"]]
        row["confirmed_unintended_groups"] = sum(group["classification"] == "unintended" for group in confirmed)
        row["confirmed_unresolved_groups"] = sum(group["classification"] == "unresolved" for group in confirmed)
        row["diagnostic_pending_review"] = any(group["classification"] == "pending_review" for group in confirmed)
        statuses = {row[f"{mode}_ci"] for mode in SANITIZERS}
        row["either_ci"] = "configured" if "configured" in statuses else "uncertain" if "uncertain" in statuses else "absent"
    stable = sum(row["baseline_passed"] for row in rows)
    instrumented = sum(any(row[f"{mode}_executed"] for mode in SANITIZERS) for row in rows)
    unintended = sum(row["confirmed_unintended_groups"] > 0 for row in rows)
    outcomes = Counter(row["run_state"] for row in rows)
    repeated_categories = Counter(
        category for repository_groups in confirmed_by_repository.values()
        for category in {(group["kind"], group["category"]) for group in repository_groups}
    )
    unintended_categories = Counter(
        category for repository_groups in confirmed_by_repository.values()
        for category in {category_family(group) for group in repository_groups
                         if group["classification"] == "unintended"}
    )
    return {
        "cohort": {"admitted": len(rows), "target": cohort.get("target"), "cutoff_rank": cohort.get("cutoff_rank"),
                   "frozen": cohort.get("complete") is True,
                   "assessed_through_rank": cohort.get("assessed_through_rank"),
                   "decision_counts": cohort.get("decision_counts", {}),
                   "unresolved_before_cutoff": cohort.get("unresolved_before_cutoff", [])},
        "executions_complete": bool(rows) and outcomes["finished"] == len(rows),
        "run_states": dict(outcomes),
        "baseline_statuses": dict(Counter(row["baseline_status"] for row in rows if row["run_state"] == "finished")),
        "baseline_barriers": dict(Counter(row["baseline_barrier"] for row in rows if row["baseline_barrier"])),
        "rq1": {mode: dict(Counter(row[f"{mode}_ci"] for row in rows)) for mode in (*SANITIZERS, "either")},
        "ci_reviewed": sum(row["asan_ci_reviewed"] or row["ubsan_ci_reviewed"] for row in rows),
        "rq2": {"baseline_passed": stable, "instrumented_either": instrumented,
                "instrumented_asan": sum(row["asan_executed"] for row in rows),
                "instrumented_ubsan": sum(row["ubsan_executed"] for row in rows),
                "observed_dependency_deviations": sum(row["dependency_deviation"] for row in rows),
                "repositories_with_unintended": unintended,
                "repositories_with_confirmed": sum(row["confirmed_groups"] > 0 for row in rows),
                "repeated_categories_by_repository": [
                    {"sanitizer": kind, "category": category, "repositories": count}
                    for (kind, category), count in sorted(
                        repeated_categories.items(), key=lambda item: (-item[1], item[0])
                    )
                ],
                "repositories_pending_review": sum(row["diagnostic_pending_review"] for row in rows),
                "repositories_unresolved_only": sum(
                    row["confirmed_unresolved_groups"] > 0 and row["confirmed_unintended_groups"] == 0
                    for row in rows
                ),
                "group_counts": dict(Counter(group["classification"] for group in groups if group["confirmed"])),
                "confirmed_unintended_by_category": dict(Counter(
                    group["category"] for group in groups
                    if group["confirmed"] and group["classification"] == "unintended"
                )),
                "unintended_categories_by_repository": [
                    {"sanitizer": kind, "category": category, "repositories": count}
                    for (kind, category), count in sorted(
                        unintended_categories.items(), key=lambda item: (-item[1], item[0])
                    )
                ],
                "consistent_groups": sum(group["confirmed"] and len(group["initial_runs"]) == 3 for group in groups),
                "intermittent_groups": sum(group["confirmed"] and len(group["initial_runs"]) < 3 for group in groups),
                "unconfirmed_groups": sum(not group["confirmed"] for group in groups),
                "signatureless_occurrences": sum(row["signatureless_occurrences"] for row in rows)},
        "review": reviews,
    }


def rate(count, total):
    return f"{count}/{total} ({count / total:.1%})" if total else "—"


def render_report(summary):
    cohort, rq2 = summary["cohort"], summary["rq2"]
    admitted, baseline, instrumented = cohort["admitted"], rq2["baseline_passed"], rq2["instrumented_either"]
    finished = summary["run_states"].get("finished", 0)
    coverage = f"The draw-order audit admitted {admitted} repositories with verified eligibility"
    if cohort["assessed_through_rank"]:
        coverage += f" through draw rank {cohort['assessed_through_rank']}"
    coverage += "."
    if cohort["decision_counts"].get("excluded"):
        coverage += f" The audit excluded {cohort['decision_counts']['excluded']} candidates."
    unresolved_ranks = [str(int(key.split("-", 1)[0])) for key in cohort["unresolved_before_cutoff"]]
    if unresolved_ranks:
        if len(unresolved_ranks) == 1 and cohort["decision_counts"].get("unavailable") == 1:
            coverage += f" The source at rank {unresolved_ranks[0]} was unavailable, so its eligibility remains unresolved."
        else:
            coverage += f" Eligibility remains unresolved at draw ranks {', '.join(unresolved_ranks)}."
    coverage += f" The results describe the {admitted} verified, accessible repositories."
    execution = f"{finished} of {admitted} admitted repositories have a recorded run outcome under the current build settings."
    changed = summary["run_states"].get("configuration_changed", 0)
    if changed == 1:
        execution += " One other repository has a recorded outcome under an earlier build configuration."
    elif changed:
        execution += f" Another {changed} have a recorded outcome under an earlier build configuration."
    rows = []
    for mode, name in (("asan", "ASan"), ("ubsan", "UBSan"), ("either", "Either")):
        statuses = summary["rq1"][mode]
        rows.append(f"| {name} | {rate(statuses.get('configured', 0), admitted)} | "
                    f"{statuses.get('absent', 0)} | {statuses.get('uncertain', 0)} |")
    adoption_rows = "\n".join(rows)
    ci_review = ""
    review_links = ""
    if summary["ci_reviewed"]:
        review_links = " " + " · ".join(f"[{Path(path).name}]({path})" for path in summary["ci_review_paths"])
        ci_review = (f" Targeted agent reviews traced additional pinned workflow and build evidence for "
                     f"{summary['ci_reviewed']} repositories.")
    either = summary["rq1"]["either"]
    lower, uncertain = either.get("configured", 0), either.get("uncertain", 0)
    bounds = ""
    if admitted and uncertain:
        bounds = (f" The configured share for either sanitizer could range from {lower / admitted:.1%} to "
                  f"{(lower + uncertain) / admitted:.1%}, depending on the unresolved cases.")
    adoption_validation = " Independent validation by team members remains a separate methodology check."
    if validation_path := summary.get("rq1_validation"):
        adoption_validation = (
            " An independent agent reviewed all pinned workflows, and the lead reconciled differences against "
            f"the source evidence. [Adoption review]({validation_path})"
        )
    counts = rq2["group_counts"]
    confirmed = sum(counts.values())
    pending = counts.get("pending_review", 0)
    reviews = summary["review"]
    if pending and not reviews["paired"]:
        detection = (f"All {confirmed} repeated groups await paired review. "
                     "The rate of unintended findings is pending until those reviews are reconciled.")
    elif pending:
        detection = (f"{pending} of {confirmed} repeated groups still need a reconciled review. "
                     f"The reviewed unintended count is a minimum of {rq2['repositories_with_unintended']} repositories.")
    else:
        unintended = rq2["repositories_with_unintended"]
        detection = (f"Reconciled reviewers classified repeated reports as unintended in "
                     f"**{rate(unintended, baseline)}** baseline-passing repositories and "
                     f"**{rate(unintended, instrumented)}** repositories reaching instrumented tests.")
        additional = rq2["repositories_unresolved_only"]
        if additional:
            detection += (f" The count could rise from {unintended} to {unintended + additional} if each "
                          f"of the {additional} additional repositories with unresolved evidence had an "
                          "unintended report.")
        if not confirmed:
            detection = "The completed executions contain zero repeated groups with a matching signature."
    remaining = admitted - finished
    if not instrumented:
        detection = "RQ2 has no estimate yet because no completed repository record contains verified instrumented tests."
    elif remaining:
        detection = "RQ2 describes the completed executions in this partial snapshot. " + detection
    agreement = (f"The supplied reviewers agreed on {rate(reviews['agreed'], reviews['paired'])} paired decisions."
                 if reviews["paired"] else "Independent review agreement is pending.")
    if reviews.get("provenance") == "agent":
        decision_label = "group decision" if reviews["adjudicated"] == 1 else "group decisions"
        agreement = (
            f"Two independent agent reviews agreed on {rate(reviews['agreed'], reviews['paired'])} paired "
            f"decisions in the final review round. The lead adjudicated {reviews['adjudicated']} "
            f"{decision_label}. The team's human validation remains outstanding."
        )
    if reviews["recoding_needed"]:
        agreement += " Agreement is below 80%, so the affected decisions require independent recoding."
    blockers = summary["baseline_barriers"]
    barriers = ", ".join(f"{name} ({count})" for name, count in sorted(blockers.items()))
    barriers = f" Baseline barrier counts by phase are {barriers}." if barriers else ""
    group_summary = ""
    if instrumented:
        group_summary = (
            f"\n\nAmong the matching groups, {rq2['consistent_groups']} appeared in all three initial runs and"
            f" {rq2['intermittent_groups']} recurred after appearing in one or two."
            f" A further {rq2['unconfirmed_groups']} groups lacked a confirmation match."
            f" {rq2['signatureless_occurrences']} observations lacked a comparable signature."
            " A source location can contribute multiple groups when several CTest tests report it."
            " The repository-level measure counts each repository once."
            " The [review index](diagnostic-groups.json) links group signatures to the run records."
        )
        sanitizer_names = {"asan": "ASan", "lsan": "LSan", "ubsan": "UBSan"}
        unintended_categories = rq2["unintended_categories_by_repository"][:2]
        if unintended_categories and not pending:
            leading = " and ".join(
                f"{sanitizer_names[item['sanitizer']]} {item['category']} ({item['repositories']})"
                for item in unintended_categories
            )
            group_summary += f" The leading unintended categories by repository were {leading}."
        elif rq2["repeated_categories_by_repository"]:
            leading = ", ".join(
                f"{sanitizer_names[item['sanitizer']]} {item['category'].rstrip(':').removesuffix(' of')}"
                f" ({item['repositories']})"
                for item in rq2["repeated_categories_by_repository"][:5]
            )
            group_summary += f" The most common repeated categories by repository were {leading}."
    attribution = ""
    if confirmed and not pending:
        classification_rows = "\n".join(
            f"| {name.replace('-', ' ').capitalize()} | {counts.get(name, 0)} |"
            for name in ("unintended", "documented", "deliberate-negative", "dependency", "test-artifact", "unresolved")
        )
        attribution = (
            "\n\n| Attribution | Confirmed diagnostic groups |\n"
            f"| --- | ---: |\n{classification_rows}\n"
        )
        if reviews.get("packet"):
            attribution += (f"\nThe [RQ2 review packet]({reviews['packet']}) records the evidence mapping, "
                            "adjudications, and repository-level category counts.")
    remaining_questions = ""
    if rq3 := summary.get("rq3"):
        categories = rq3["categories"]
        attempted = rq3["denominators"]
        baseline_barriers = categories["baseline"].get("dependencies-environment", 0)
        asan_barriers = categories["asan"].get("build-configuration", 0)
        ubsan_barriers = categories["ubsan"].get("build-configuration", 0)
        remaining_questions += (
            "\n## RQ3 · Integration barriers\n\n"
            f"Dependencies or the environment blocked {rate(baseline_barriers, attempted['baseline'])} "
            "baseline attempts. Build configuration was the most common identified sanitizer-specific "
            f"barrier, affecting {rate(asan_barriers, attempted['asan'])} ASan and "
            f"{rate(ubsan_barriers, attempted['ubsan'])} UBSan arms. "
            f"[Barrier analysis]({rq3['report_path']})\n"
        )
    if rq4 := summary.get("rq4"):
        restored = rq4["outcomes"].get("Enabled", 0)
        remaining_questions += (
            "\n## RQ4 · Configuration interventions\n\n"
            f"Small configuration changes enabled repeatable instrumented test execution in "
            f"{restored} of {rq4['cases']} frozen cases. The cases were selected to span observed "
            "integration barriers. Each result describes its pinned project and study environment. "
            f"[Before-and-after results]({rq4['report_path']})\n"
        )
    if replication_path := summary.get("replication_guide"):
        remaining_questions += (
            "\n## Replication\n\n"
            f"The package contains the pinned manifests, build inputs, trial records, and review ledgers. "
            f"[Replication guide]({replication_path})\n"
        )
    return f"""# Corrected sanitizer study

{coverage}

{execution}{barriers} The [repository table](repositories.csv) traces each decision to its pinned manifest and available experiment record.

## RQ1 · Configured sanitizer adoption

| Sanitizer | Configured | Absent | Uncertain |
| --- | ---: | ---: | ---: |
{adoption_rows}

Configured cases have pinned workflow evidence connecting an instrumented build to a project unit, integration, or smoke test. The classifications measure workflow configuration at a fixed commit and exclude standalone fuzzing or build-only jobs.{ci_review} Unresolved conditions, commands, or action implementations remain uncertain.{bounds}{adoption_validation}{review_links}

## RQ2 · Additional sanitizer observations

| Stage | Repositories |
| --- | ---: |
| Passed all three baseline suites | {rate(baseline, finished)} |
| Reached verified ASan execution | {rate(rq2['instrumented_asan'], baseline)} |
| Reached verified UBSan execution | {rate(rq2['instrumented_ubsan'], baseline)} |
| Reached either instrumented suite | {rate(instrumented, baseline)} |
| Had a matching initial and confirmation observation, among baseline-passing repositories | {rate(rq2['repositories_with_confirmed'], baseline)} |
| Had a matching initial and confirmation observation, among instrumented repositories | {rate(rq2['repositories_with_confirmed'], instrumented)} |

{detection}{group_summary}{attribution}

The baseline denominator includes repositories that later encountered sanitizer barriers. The instrumented denominator describes projects where instrumentation checks passed, the test inventory and observed CMake dependency commits matched baseline, and CTest recorded actual tests. We could compare Git revisions where the builds recorded them. Tarballs and other download methods remain a limitation. {agreement}
{remaining_questions}"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, default=STUDY / "inputs" / "cohort.json")
    parser.add_argument("--manifests", type=Path, default=STUDY / "inputs" / "manifests")
    parser.add_argument("--results", type=Path, default=STUDY / "results")
    parser.add_argument("--out", type=Path, default=STUDY / "report")
    parser.add_argument("--ci-review", type=Path, action="append", help="pinned CI evidence ledger; may be repeated")
    parser.add_argument("--image", type=Path, default=STUDY / "environment" / "study-image.json")
    parser.add_argument("--recipes", type=Path, default=STUDY / "inputs" / "recipes.json")
    parser.add_argument("--reviews-a", type=Path)
    parser.add_argument("--reviews-b", type=Path)
    parser.add_argument("--adjudications", type=Path)
    parser.add_argument("--review-provenance", choices=("agent", "human"),
                        help="provenance of explicitly supplied RQ2 review files")
    args = parser.parse_args(argv)
    try:
        cohort = load_cohort(args.cohort)
        review_paths = args.ci_review or [
            STUDY / "inputs" / name for name in ("ci-review.json", "ci-review-early.json", "ci-review-late.json")
        ]
        review_paths = [path for path in review_paths if path.is_file()]
        ci_reviews = load_ci_reviews(*review_paths)
        default_study = (
            args.cohort.resolve() == STUDY / "inputs" / "cohort.json"
            and args.results.resolve() == STUDY / "results"
            and args.manifests.resolve() == STUDY / "inputs" / "manifests"
        )
        adoption_adjudications = STUDY / "inputs" / "rq1-review" / "adjudications.json"
        if default_study and not args.ci_review and adoption_adjudications.is_file():
            ci_reviews.update(load_ci_reviews(adoption_adjudications))
            review_paths.append(adoption_adjudications)
        image_digest = read_json(args.image)["image_index_digest"] if args.image.is_file() else None
        recipes = read_json(args.recipes) if args.recipes.is_file() else None
        rows = []
        groups = []
        for key in cohort["selected"]:
            row, repository_groups = collect(key, args.manifests, args.results, args.out, ci_reviews, image_digest, recipes)
            rows.append(row)
            groups.extend(repository_groups)
        group_ids = {group["group_id"] for group in groups}
        review_files = (args.reviews_a, args.reviews_b, args.adjudications)
        provenance = args.review_provenance
        use_saved_reviews = (
            not any(review_files)
            and default_study
            and RQ2_REVIEWS.is_dir()
        )
        if use_saved_reviews:
            review_files = tuple(RQ2_REVIEWS / name for name in
                                 ("reviewer-a.json", "reviewer-b.json", "adjudications.json"))
            provenance = "agent"
        reviews = [load_reviews(path, group_ids) for path in review_files]
        reconciliation = reconcile(groups, *reviews)
        if provenance and reconciliation["paired"]:
            reconciliation["provenance"] = provenance
        if use_saved_reviews:
            reconciliation["packet"] = os.path.relpath(STUDY / "report" / "RQ2-REVIEW-PACKET.md", args.out)
        summary = summarize(cohort, rows, groups, reconciliation)
        summary["ci_review_paths"] = [os.path.relpath(path, args.out) for path in review_paths]
        summary["image_digest"] = image_digest
        if default_study:
            for section, name, title in (
                ("rq3", "rq3-summary.json", "RQ3-BARRIERS.md"),
                ("rq4", "rq4-summary.json", "RQ4-INTERVENTIONS.md"),
            ):
                source = STUDY / "report" / name
                if source.is_file():
                    data = read_json(source)
                    summary[section] = (
                        {"cases": len(data["cases"]), "outcomes": data["outcomes"]}
                        if section == "rq4" else data
                    )
                    summary[section]["report_path"] = os.path.relpath(STUDY / "report" / title, args.out)
            for field, source in (
                ("rq1_validation", STUDY / "report" / "RQ1-VALIDATION.md"),
                ("replication_guide", STUDY / "REPLICATION.md"),
            ):
                if source.is_file() and (field != "rq1_validation" or not args.ci_review):
                    summary[field] = os.path.relpath(source, args.out)
        args.out.mkdir(parents=True, exist_ok=True)
        if rows:
            path = args.out / "repositories.csv"
            temporary = path.with_suffix(".csv.tmp")
            with temporary.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            temporary.replace(path)
        else:
            write_file(args.out / "repositories.csv", "key,repository,commit\n")
        for name, data in (("summary", summary), ("diagnostic-groups", groups)):
            write_file(args.out / f"{name}.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        write_file(args.out / "STUDY-REPORT.md", render_report(summary))
    except (OSError, KeyError, ValueError, TypeError) as error:
        print(f"Study report failed: {error}", file=sys.stderr)
        return 1
    print(f"Wrote study report for {len(rows)} repositories to {args.out}")
    return int(any(row["run_state"] == "identity_mismatch" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
