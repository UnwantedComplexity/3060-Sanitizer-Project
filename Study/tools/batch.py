"""Run a frozen cohort in independently disposable Debian guests."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
KEY = re.compile(r"[0-9]{4}-[A-Za-z0-9_.-]+")
COMMIT = re.compile(r"[a-f0-9]{40}")


def read(path, default=None):
    return json.loads(path.read_text()) if path.is_file() else default


def write(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


def cohort_keys(options):
    cohort = read(options.cohort)
    if cohort is None:
        raise ValueError(f"No audited cohort at {options.cohort}")
    keys = cohort["selected"]
    if (
        not isinstance(keys, list) or any(not isinstance(key, str) or not KEY.fullmatch(key) for key in keys)
        or len(set(keys)) != len(keys) or keys != sorted(keys)
    ):
        raise ValueError("Expected unique repository keys in draw order")
    if getattr(options, "keys", None):
        requested = set(options.keys.split(","))
        unknown = requested.difference(keys)
        if unknown:
            raise ValueError(f"Keys outside audited cohort: {', '.join(sorted(unknown))}")
        return [key for key in keys if key in requested]
    return keys


def job_state(directory):
    result = read(directory / "result.json", {})
    if result.get("state") == "finished":
        return "finished"
    controller = read(directory / "controller.json", {})
    if controller.get("state") == "failed":
        return "failed"
    return "in_progress" if result else "pending"


def status(options):
    keys = cohort_keys(options)
    counts = {"total": len(keys), "finished": 0, "failed": 0, "in_progress": 0, "pending": 0,
              "baseline_passed": 0, "asan_ran": 0, "ubsan_ran": 0}
    failures = []
    for key in keys:
        directory = options.results / key
        state = job_state(directory)
        counts[state] += 1
        if state == "failed":
            failures.append(key)
        if state != "finished":
            continue
        result = read(directory / "result.json")
        counts["baseline_passed"] += bool(result.get("baseline_passed"))
        for mode in ("asan", "ubsan"):
            counts[f"{mode}_ran"] += bool(result.get("modes", {}).get(mode, {}).get("runs"))
    print(json.dumps({**counts, "runner_failures": failures}, indent=2))


def check_image(image_settings):
    image = image_settings["image_reference"]
    inspected = subprocess.run(["container", "image", "inspect", image],
                               capture_output=True, text=True, check=True, timeout=60)
    digest = json.loads(inspected.stdout)[0]["configuration"]["descriptor"]["digest"]
    if digest != image_settings["image_index_digest"]:
        raise ValueError(f"Image {image} has {digest}, expected {image_settings['image_index_digest']}")
    return image, digest


def bind(source, target, writable=False):
    access = "" if writable else ",readonly"
    return ["--mount", f"type=bind,source={source.resolve()},target={target}{access}"]


def active_guests(results):
    listing = subprocess.check_output(["container", "list", "--format", "json"], timeout=60)
    active = {}
    for entry in json.loads(listing):
        name = entry.get("id") or entry.get("configuration", {}).get("id", "")
        if not name.startswith("cois-study-"):
            continue
        inspected = subprocess.run(["container", "inspect", name], capture_output=True, timeout=30)
        if inspected.returncode:
            continue
        config = json.loads(inspected.stdout)[0]["configuration"]
        for mount in config.get("mounts", []):
            if mount.get("destination") == "/output":
                source = Path(mount["source"]).resolve()
                if source.parent == results.resolve() and KEY.fullmatch(source.name):
                    active[source.name] = name
    return active


def wait_for_guest(name, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(["container", "inspect", name], capture_output=True, timeout=30)
        if result.returncode or json.loads(result.stdout)[0]["status"]["state"] != "running":
            return
        time.sleep(5)
    raise ValueError(f"Existing guest {name} has not completed")


def plan(options, key, recipes):
    manifest = read(options.manifests / f"{key}.json")
    if not manifest or manifest.get("key") != key or not COMMIT.fullmatch(manifest.get("commit") or ""):
        raise ValueError(f"{key}: missing or invalid pinned manifest")
    checkout = options.checkouts / key
    if not checkout.is_dir():
        raise ValueError(f"{key}: missing checkout at {checkout}")
    recipe = recipes.get(manifest["repository"])
    if recipe:
        if recipe.get("commit") != manifest["commit"]:
            raise ValueError(f"{key}: recipe commit differs from the audited commit")
        manifest["recipe"] = recipe
    return manifest, checkout


def run_job(options, key, manifest, checkout, image, digest, active):
    if key in active:
        wait_for_guest(active[key], options.job_timeout)
    directory = options.results / key
    result = read(directory / "result.json", {})
    if result:
        captured = result["manifest"]
        fields = ("key", "repository", "commit", "source_dir", "cmake_args", "recipe")
        compatible = (all(captured.get(field) == manifest.get(field) for field in fields)
                      and result["settings"]["image_digest"] == digest
                      and result["settings"]["build_jobs"] == options.cpus)
        if compatible:
            manifest = captured
        elif not options.refresh_changed:
            return key, "build inputs changed; use --refresh-changed or a new results directory"
        else:
            history = options.results / ".previous" / key
            history.mkdir(parents=True, exist_ok=True)
            directory.rename(history / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f"))
            result = {}
    if result.get("state") == "finished":
        return key, "finished"

    directory.mkdir(exist_ok=True)
    write(directory / "plan.json", manifest)
    previous = read(directory / "controller.json", {}).get("attempts", [])
    for _ in range(2):
        name = f"cois-study-{uuid4().hex[:12]}"
        docker_options = (["--cap-add", "SYS_ADMIN", "--cap-add", "NET_ADMIN", "--read-only-path", "NONE"]
                          if manifest.get("recipe", {}).get("docker") else [])
        launch = [
            "container", "run", "--rm", "--name", name,
            "--cpus", str(options.cpus), "--memory", f"{options.memory}G",
            *docker_options,
            "--entrypoint", "/usr/bin/python3",
            *bind(ROOT / "tools", "/study"),
            *bind(checkout, "/checkout"),
            *bind(directory, "/output", writable=True),
            image, "/study/runner.py", "/output/plan.json", "/checkout", "/output",
            "--image", image, "--image-digest", digest, "--build-jobs", str(options.cpus),
            "--guest-loopback",
        ]
        log = directory / f"launch-{len(previous) + 1}.log"
        started = datetime.now(timezone.utc).isoformat()
        try:
            with log.open("w") as output:
                process = subprocess.run(launch, stdout=output, stderr=subprocess.STDOUT,
                                         timeout=options.job_timeout)
            error = f"guest returned {process.returncode} without a valid terminal result"
        except subprocess.TimeoutExpired:
            subprocess.run(["container", "delete", "--force", name],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            error = "guest exceeded job timeout"
        result = read(directory / "result.json", {})
        if result.get("state") == "finished" and result.get("commit") == manifest["commit"]:
            if error.startswith("guest returned 0"):
                log.unlink()
            if previous:
                write(directory / "controller.json", {"state": "recovered", "attempts": previous})
            (directory / ".runner.lock").unlink(missing_ok=True)
            (directory / "plan.json").unlink(missing_ok=True)
            return key, "finished"
        previous.append({"started_at": started, "log": log.name, "error": error})
        write(directory / "controller.json", {"state": "failed", "attempts": previous})
    return key, error


def run(options):
    keys = cohort_keys(options)
    if not keys:
        raise ValueError("No repositories selected")
    if min(options.workers, options.cpus, options.memory, options.job_timeout) < 1:
        raise ValueError("Worker count, job budget and assigned guest resources must be positive")
    recipes = read(options.recipes, {})
    plans = {key: plan(options, key, recipes) for key in keys}
    if options.dry_run:
        for key in keys:
            print(key, plans[key][0]["commit"], plans[key][0].get("source_dir") or ".")
        return 0
    image, digest = check_image(read(options.image))
    options.results.mkdir(parents=True, exist_ok=True)
    with (options.results / ".batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = active_guests(options.results)
        keys.sort(key=lambda key: key not in active)
        with ThreadPoolExecutor(max_workers=options.workers) as pool:
            futures = {pool.submit(run_job, options, key, *plans[key], image, digest, active): key for key in keys}
            failures = 0
            try:
                for completed, future in enumerate(as_completed(futures), 1):
                    try:
                        key, outcome = future.result()
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        key, outcome = futures[future], str(error)
                    failures += outcome != "finished"
                    print(f"[{completed}/{len(keys)}] {key} {outcome}", flush=True)
            except KeyboardInterrupt:
                for future in futures:
                    future.cancel()
                print("Dispatch stopped. Waiting for active guests to finish.", file=sys.stderr)
                return 130
    return int(bool(failures))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run")
    paths = {"--cohort": ROOT / "inputs/cohort.json", "--results": ROOT / "results"}
    for command in (run_parser, commands.add_parser("status")):
        for name, path in paths.items():
            command.add_argument(name, type=Path, default=path)
    for name, path in {
        "--manifests": ROOT / "inputs/manifests", "--checkouts": ROOT / ".cache/checkouts",
        "--image": ROOT / "environment/study-image.json", "--recipes": ROOT / "inputs/recipes.json",
    }.items():
        run_parser.add_argument(name, type=Path, default=path)
    run_parser.add_argument("--keys", help="comma-separated audited repository keys")
    run_parser.add_argument("--workers", type=int, default=4)
    run_parser.add_argument("--cpus", type=int, default=4)
    run_parser.add_argument("--memory", type=int, default=4, help="GiB per guest")
    run_parser.add_argument("--job-timeout", type=int, default=10800)
    run_parser.add_argument("--dry-run", action="store_true")
    run_parser.add_argument("--refresh-changed", action="store_true",
                            help="archive and rerun entries whose pinned build settings changed")
    options = parser.parse_args(argv)
    try:
        if options.command == "status":
            return status(options)
        return run(options)
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"study: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
