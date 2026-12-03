"""Run three independent, pinned trials per RQ4 configuration."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from batch import ROOT, bind, check_image, read, write

FROZEN = ROOT / "inputs/rq4-cases.json"
SETTINGS = ROOT / "inputs/rq4-interventions"
RESULTS = ROOT / "results/interventions"


def case_inputs(case, side, digest, draft=None):
    key = case["key"]
    reference_run = read(ROOT / "results" / key / "result.json")
    original = reference_run["manifest"]
    if reference_run["commit"] != case["commit"] or reference_run["settings"]["image_digest"] != digest:
        raise ValueError(f"{key}: reference commit or image does not match the frozen plan")
    baseline = reference_run["modes"]["baseline"]
    reference = {"commit": case["commit"], "image_digest": digest,
                 "normalized_inventory": baseline["normalized_inventory"],
                 "fetched_git_revisions": baseline.get("fetched_git_revisions", {})}
    intervention = None
    manifest = dict(original)
    if side != "before":
        intervention = read(draft or SETTINGS / f"{key}.json")
        if intervention is None or intervention["key"] != key or intervention["mode"] != case["mode"]:
            raise ValueError(f"{key}: missing or mismatched intervention")
        if intervention["commit"] != case["commit"]:
            raise ValueError(f"{key}: intervention uses a different source commit")
        manifest["cmake_args"] = original["cmake_args"] + intervention.get("cmake_args", [])
        if intervention.get("recipe"):
            manifest["recipe"] = {**original.get("recipe", {}), **intervention["recipe"]}
        if manifest == original:
            raise ValueError(f"{key}: modified configuration is identical")
    return manifest, reference, reference_run["settings"], intervention


def trial(options, case, trial_number, image, digest):
    key = case["key"]
    mode = case["mode"]
    manifest, reference, settings, intervention = case_inputs(case, options.side, digest, options.draft)
    directory = RESULTS / key / options.label / f"trial-{trial_number}"
    directory.mkdir(parents=True, exist_ok=True)
    plan = {
        "key": key, "mode": mode, "trial": trial_number, "configuration": options.side,
        "image_digest": digest, "manifest": manifest, "reference": reference,
        "build_jobs": settings["build_jobs"], "memory_gib": 4, "intervention": intervention,
    }
    with (directory / ".trial.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (directory / "plan.json").is_file() and read(directory / "plan.json") != plan:
            raise ValueError(f"Trial directory already contains another configuration: {directory}")
        result = read(directory / "result.json", {})
        if result.get("state") == "finished":
            if result["commit"] != case["commit"] or result["settings"]["trial_mode"] != mode:
                raise ValueError(f"Trial output identity mismatch: {directory}")
            return "already finished"
        write(directory / "plan.json", plan)
        write(directory / "manifest.json", manifest)
        write(directory / "baseline-reference.json", reference)
        docker_options = (["--cap-add", "SYS_ADMIN", "--cap-add", "NET_ADMIN", "--read-only-path", "NONE"]
                          if manifest.get("recipe", {}).get("docker") else [])
        for attempt in range(1, 3):
            name = f"cois-study-rq4-{uuid4().hex[:10]}"
            command = [
                "container", "run", "--rm", "--name", name, "--cpus", str(settings["build_jobs"]),
                "--memory", "4G", *docker_options, "--entrypoint", "/usr/bin/python3",
                *bind(ROOT / "tools", "/study"),
                *bind(ROOT / ".cache/checkouts" / key, "/checkout"),
                *bind(directory, "/output", writable=True),
                image, "-B", "/study/runner.py", "/output/manifest.json", "/checkout", "/output",
                "--image", image, "--image-digest", digest, "--guest-loopback",
                "--trial-mode", mode, "--trial-reference", "/output/baseline-reference.json",
                "--clang", settings["c_compiler"], "--clangxx", settings["cxx_compiler"],
            ]
            for field in ("configure_timeout", "build_timeout", "test_timeout", "suite_timeout", "build_jobs"):
                command.extend(("--" + field.replace("_", "-"), str(settings[field])))
            log = directory / f"guest-{attempt}.log"
            if log.exists():
                log = directory / f"guest-{uuid4().hex[:8]}.log"
            try:
                with log.open("w") as file:
                    subprocess.run(command, stdout=file, stderr=subprocess.STDOUT, timeout=2700, check=True)
            except subprocess.TimeoutExpired:
                subprocess.run(["container", "delete", "--force", name], capture_output=True,
                               timeout=90, check=False)
            except subprocess.CalledProcessError:
                pass
            result = read(directory / "result.json", {})
            if result.get("state") == "finished" and result["commit"] == case["commit"]:
                return result["modes"][mode]["status"]
        raise ValueError(f"Guest failed to produce a terminal record: {directory}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("side", choices=("before", "after", "development"))
    parser.add_argument("--keys", nargs="+", help="restrict the run to frozen case keys")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--draft", type=Path, help="explicit configuration for a single development trial")
    parser.add_argument("--label", help="separate directory label for a development trial")
    options = parser.parse_args(argv)
    if not 1 <= options.workers <= 4:
        parser.error("Choose one to four parallel guests")
    if options.side == "development":
        if not (options.draft and options.keys and len(options.keys) == 1
                and options.label and re.fullmatch(r"dev-[a-zA-Z0-9-]+", options.label)):
            parser.error("Development requires one key, a draft, and a dev-* label")
    elif options.draft or options.label:
        parser.error("Drafts and alternate labels apply only to development")
    else:
        options.label = options.side
    try:
        selection = read(FROZEN)
        if not selection or not selection["frozen_at_utc"]:
            raise ValueError("RQ4 case selection must be frozen before trials")
        cases = selection["cases"]
        available = {case["key"] for case in cases}
        if options.keys:
            if set(options.keys) - available:
                raise ValueError("All requested keys must appear in the frozen case selection")
            cases = [case for case in cases if case["key"] in options.keys]
        image, digest = check_image(read(ROOT / "environment/study-image.json"))
        trials = 1 if options.side == "development" else selection["trials_per_configuration"]
        failures = 0
        with ThreadPoolExecutor(max_workers=options.workers) as pool:
            tasks = {pool.submit(trial, options, case, number, image, digest): (case["key"], number)
                     for case in cases for number in range(1, trials + 1)}
            for task in as_completed(tasks):
                key, number = tasks[task]
                try:
                    outcome = task.result()
                except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
                    outcome = str(error)
                    failures += 1
                print(f"{key} {options.label} {number}/{trials} {outcome}", flush=True)
        return int(bool(failures))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(f"RQ4 trial dispatch failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
