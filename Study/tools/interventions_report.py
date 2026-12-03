"""Summarize the frozen before-and-after integration trials."""

from __future__ import annotations

from collections import Counter
from statistics import median
import sys
from xml.etree import ElementTree as ET

from batch import ROOT, read, write
from interventions import FROZEN, RESULTS, SETTINGS

NAMES = {"asan": "ASan", "ubsan": "UBSan"}


def read_trial(case, side, number, intervention=None):
    key = case["key"]
    mode = case["mode"]
    path = RESULTS / key / side / f"trial-{number}" / "result.json"
    result = read(path)
    if result is None:
        return {"trial": number, "status": "missing"}
    plan = read(path.with_name("plan.json"))
    settings = result["settings"]
    if (
        result["state"] != "finished" or result["commit"] != case["commit"]
        or plan["configuration"] != side or plan["trial"] != number
        or plan["key"] != key or plan["mode"] != mode or plan["intervention"] != intervention
        or plan["manifest"] != result["manifest"] or settings["trial_mode"] != mode
        or settings["image_digest"] != plan["image_digest"] or settings["build_attempts"] != 1
        or settings["repetitions"] != 1
    ):
        raise ValueError(f"Trial record does not match the frozen case: {path}")
    arm = result["modes"][mode]
    runs = arm["runs"]
    verified = arm.get("instrumentation", {}).get("verified", False)
    reference = settings["trial_reference"]
    equivalent = arm.get("normalized_inventory") == reference["normalized_inventory"]
    same_dependencies = arm.get("fetched_git_revisions") == reference["fetched_git_revisions"]
    run = runs[0] if runs else {}
    timeouts = []
    if run.get("junit"):
        junit = ET.parse(path.parent / run["junit"])
        timeouts = [
            test.get("name") for test in junit.iter("testcase")
            if any("timeout" in failure.get("message", "").lower() for failure in test.findall("failure"))
        ]
    complete = verified and equivalent and same_dependencies and len(runs) == 1 and (
        run["counts"]["complete"] and run["status"] != "timeout" and not timeouts
    )
    return {
        "trial": number,
        "status": arm["status"],
        "barrier_phase": arm.get("barrier_phase"),
        "instrumentation_verified": verified,
        "inventory_equivalent": equivalent,
        "recorded_dependencies_equivalent": same_dependencies,
        "complete_intended_suite": complete,
        "passed": complete and run["status"] == "passed",
        "diagnostics": len(run.get("diagnostics", [])),
        "timed_out_tests": timeouts,
        "builds": [
            {stage: {"status": attempt[stage]["status"],
                     "duration_seconds": attempt[stage]["duration_seconds"]}
             for stage in ("configure", "build") if stage in attempt}
            for attempt in arm["builds"]
        ],
        "test_seconds": run.get("duration_seconds") if complete else None,
        "result": path.relative_to(ROOT).as_posix(),
    }


def summarize(trials):
    complete_times = [t["test_seconds"] for t in trials if t.get("complete_intended_suite")]
    return {
        "trial_outcomes": dict(Counter(t["status"] for t in trials)),
        "recorded_trials": sum(t["status"] != "missing" for t in trials),
        "complete_suites": len(complete_times),
        "clean_suites": sum(bool(t.get("passed")) for t in trials),
        "median_complete_suite_seconds": median(complete_times) if complete_times else None,
        "trials": trials,
    }


def render(output):
    cases = output["cases"]
    trials = output["trials_per_configuration"]
    lines = [
        "# RQ4 · Configuration interventions",
        "",
        f"The frozen draw selected {len(cases)} repositories. Each original configuration ran in "
        f"{trials} fresh Debian guests. Where evidence supported a change, the modified configuration "
        f"also ran in {trials} fresh guests with the same baseline reference. "
        "A complete suite required verified instrumentation, matching recorded dependency revisions, "
        "the intended test inventory, and a recorded outcome for every test.",
        "",
        "| Repository | Sanitizer | Original complete | Modified complete | Modified clean | Assessment |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for case in cases:
        before, after = case["before"], case["after"]
        modified = (f"{after['complete_suites']}/{after['recorded_trials']}" if after["recorded_trials"] else "—")
        clean = f"{after['clean_suites']}/{after['recorded_trials']}" if after["recorded_trials"] else "—"
        lines.append(
            f"| {case['repository']} | {NAMES[case['mode']]} | "
            f"{before['complete_suites']}/{before['recorded_trials']} | {modified} | {clean} | "
            f"{case['assessment']['outcome']} |"
        )
    lines.extend(["", "## Case notes", ""])
    for case in cases:
        assessment = case["assessment"]
        before, after = case["before"], case["after"]
        lines.extend([f"### {case['repository']} · {NAMES[case['mode']]}", "", assessment["reason"]])
        intervention = case["configuration"]
        effort = (intervention or assessment).get("effort_minutes")
        if effort is not None:
            lines.extend(["", f"Recorded case-specific work took approximately {effort:g} agent minutes."])
        times = (before["median_complete_suite_seconds"], after["median_complete_suite_seconds"])
        if times[0] is not None and times[1] is not None and times[0] > 0:
            lines.append(f"Median complete suite time was {times[0]:.2f}s before and {times[1]:.2f}s after.")
        elif times[1] is not None:
            lines.append(f"The modified complete suites had a median runtime of {times[1]:.2f}s.")
        elif times[0] is not None:
            lines.append(f"The original complete suites had a median runtime of {times[0]:.2f}s.")
        links = []
        for side in ("before", "after"):
            for t in case[side]["trials"]:
                if "result" in t:
                    links.append(f"[{side} {t['trial']}](../{t['result']})")
        if intervention:
            links.append(f"[Configuration](../inputs/rq4-interventions/{case['key']}.json)")
        links.extend(f"[Supporting evidence](../{path})" for path in assessment.get("evidence", []))
        lines.extend(["", " · ".join(links), ""])
    lines.extend([
        "The before-and-after outcomes apply to these cases and the pinned Debian ARM64 image. "
        "A reported sanitizer finding can coexist with successful integration. Runtime comparisons "
        "refer to complete CTest suites.",
        "",
        "[Frozen draw](../inputs/rq4-cases.json) · [Trial summary](rq4-summary.json) · "
        "[Selection protocol](../inputs/rq4-protocol.md)",
        "",
    ])
    return "\n".join(lines)


def main():
    try:
        selection = read(FROZEN)
        assessments = read(SETTINGS / "assessments.json")
        n = selection["trials_per_configuration"]
        results = []
        for case in selection["cases"]:
            key = case["key"]
            entry = {name: case[name] for name in ("key", "repository", "commit", "mode", "category")}
            entry["configuration"] = read(SETTINGS / f"{key}.json")
            entry["assessment"] = assessments[key]
            for side in ("before", "after"):
                change = entry["configuration"] if side == "after" else None
                entry[side] = summarize([read_trial(case, side, i, change) for i in range(1, n + 1)])
            if entry["before"]["recorded_trials"] != n or (
                entry["configuration"] is not None and entry["after"]["recorded_trials"] != n
            ):
                raise ValueError(f"{key}: incomplete trial evidence")
            if entry["assessment"]["outcome"] == "Enabled" and (
                entry["before"]["complete_suites"] == n or entry["after"]["complete_suites"] != n
            ):
                raise ValueError(f"{key}: trial outcomes do not support the enabled assessment")
            results.append(entry)
        output = {
            "seed": selection["seed"],
            "trials_per_configuration": n,
            "outcomes": dict(Counter(case["assessment"]["outcome"] for case in results)),
            "cases": results,
        }
        report = ROOT / "report"
        write(report / "rq4-summary.json", output)
        (report / "RQ4-INTERVENTIONS.md").write_text(render(output), encoding="utf-8")
        print(f"Reviewed {len(results)} frozen-case comparisons")
    except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as error:
        print(f"RQ4 report failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
