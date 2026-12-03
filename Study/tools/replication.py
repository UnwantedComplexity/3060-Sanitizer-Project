#!/usr/bin/env python3
"""Build and independently verify the study replication artifacts."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit
import zipfile


STUDY = Path(__file__).resolve().parents[1]
PROJECT = STUDY.parent
DEFAULT_ZIP = STUDY / "replication/Replication.zip"
DEFAULT_IMAGE = STUDY / "replication/Study-Image.oci.tar"
FRAME = "population-analysis/cmake-ctest-frame.csv"
FIXED = (
    "Project Proposal.md", "Data and Methodology.md", "Repository Population and Sample Size.md",
    FRAME, "population-analysis/census-summary.json", "population-analysis/sample-size.json",
    "population-analysis/screening-rules.json", "Study/README.md", "Study/REPLICATION.md", "Study/study.py",
    "Study/results/validation/check.py", "Study/results/validation/comparison.json",
    "Study/results/validation/plan.json", "Study/report/validation.md",
)
DIRECTORIES = {
    "tools": {".py"}, "tests": {".py"}, "inputs": {".csv", ".json", ".jsonl", ".md"},
    "report": {".csv", ".json", ".md"}, "environment": {".json", ".log", ".sh", ".tsv", ".txt"},
}
EVIDENCE_SUFFIXES = {".json", ".log", ".xml"}
KEY = re.compile(r"[0-9]{4}-[A-Za-z0-9_.-]+")
COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
PRIVATE_NAMES = {"auth.json", "credentials.json", "secrets.json", "tokens.json", "settings-secret.json"}
MARKDOWN_LINK = re.compile(r"\[[^\]\n]*\]\((<[^>\n]+>|[^)\s]+)\)")
REPORT_OUTPUTS = {
    "barriers": ("RQ3-BARRIERS.md", "barriers.csv", "rq3-summary.json"),
    "intervention-report": ("RQ4-INTERVENTIONS.md", "rq4-summary.json"),
    "report": ("STUDY-REPORT.md", "repositories.csv", "summary.json", "diagnostic-groups.json"),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_key(key):
    require(KEY.fullmatch(key), f"Invalid frozen repository key: {key!r}")
    return key


def included_files(root, suffixes):
    for directory, children, files in os.walk(root):
        children[:] = [name for name in children if not name.startswith(".") and name != "__pycache__"]
        for name in files:
            path = Path(directory) / name
            if name.startswith(".") or name.lower() in PRIVATE_NAMES or path.suffix not in suffixes:
                continue
            require(path.is_file() and not path.is_symlink(), f"Expected a regular file: {path}")
            yield path


def trial_directories(study, selection):
    for case in selection["cases"]:
        key = valid_key(case["key"])
        configuration = study / "inputs/rq4-interventions" / f"{key}.json"
        sides = ("before", "after") if configuration.is_file() else ("before",)
        for side in sides:
            for number in range(1, selection["trials_per_configuration"] + 1):
                yield case, study / "results/interventions" / key / side / f"trial-{number}"


def payload(project):
    study = project / "Study"
    cohort = read_json(study / "inputs/cohort.json")
    selection = read_json(study / "inputs/rq4-cases.json")
    selected = cohort["selected"]
    require(len(set(selected)) == len(selected) == cohort["target"] == cohort["admitted"],
            "Frozen cohort does not contain its full set of distinct admitted repositories")
    paths = {project / name for name in FIXED}
    for outputs in REPORT_OUTPUTS.values():
        paths.update(study / "report" / output for output in outputs)
    for directory, suffixes in DIRECTORIES.items():
        paths.update(included_files(study / directory, suffixes))
    for key in selected:
        directory = study / "results" / valid_key(key)
        result = read_json(directory / "result.json")
        manifest = read_json(study / "inputs/manifests" / f"{key}.json")
        require(result["state"] == "finished" and result["commit"] == manifest["commit"],
                f"Current run does not match its pinned manifest: {key}")
        paths.update(included_files(directory, EVIDENCE_SUFFIXES))
    for case, directory in trial_directories(study, selection):
        result = read_json(directory / "result.json")
        require(result["state"] == "finished" and result["commit"] == case["commit"],
                f"Trial does not match its frozen case: {directory}")
        paths.update(included_files(directory, EVIDENCE_SUFFIXES))
    for case in selection["cases"]:
        case_directory = study / "results/interventions" / valid_key(case["key"])
        resource_evidence = case_directory / "resource-observations.json"
        if resource_evidence.is_file():
            paths.add(resource_evidence)
        initial_linkage = case_directory / "initial-linkage-check"
        if initial_linkage.is_dir():
            paths.update(included_files(initial_linkage, EVIDENCE_SUFFIXES))
    paths.update(included_files(study / "results/validation", EVIDENCE_SUFFIXES))
    for path in paths:
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(project.resolve()),
                f"Missing or unsafe replication input: {path.relative_to(project)}")
    return paths


def result_links(node):
    if isinstance(node, dict):
        for field in ("log", "junit"):
            if node.get(field):
                yield node[field]
        if isinstance(node.get("inventory"), dict) and node["inventory"].get("path"):
            yield node["inventory"]["path"]
        for value in node.values():
            yield from result_links(value)
    elif isinstance(node, list):
        for value in node:
            yield from result_links(value)


def review_links(node):
    if isinstance(node, dict):
        for field, value in node.items():
            if field in {"evidence", "result"} and isinstance(value, str):
                yield value
            elif field == "evidence" and isinstance(value, list):
                yield from (entry for entry in value if isinstance(entry, str))
            yield from review_links(value)
    elif isinstance(node, list):
        for value in node:
            yield from review_links(value)


def pinned_source_ref(study, link):
    prefix = ".cache/checkouts/"
    if not link.startswith(prefix):
        return False
    key, _, source = link.removeprefix(prefix).partition("/")
    source_path = PurePosixPath(source)
    require(source and not source_path.is_absolute() and ".." not in source_path.parts,
            f"Invalid source citation: {link}")
    manifest = read_json(study / "inputs/manifests" / f"{valid_key(key)}.json")
    require(manifest["key"] == key and COMMIT.fullmatch(manifest["commit"]),
            f"Source citation has no pinned revision: {link}")
    return True


def check_evidence(project, paths):
    study = project / "Study"
    resolved = {path.resolve() for path in paths}
    counts = {"packaged": 0, "pinned_source": 0}

    def check(origin, base, link, allow_source=False):
        link = re.sub(r":\d+$", "", link)
        if allow_source and pinned_source_ref(study, link):
            counts["pinned_source"] += 1
            return
        require((base / link).resolve() in resolved,
                f"Missing packaged evidence {link!r} referenced by {origin.relative_to(project)}")
        counts["packaged"] += 1

    for path in sorted(paths):
        if path.name == "result.json" and path.is_relative_to(study / "results"):
            for link in result_links(read_json(path)):
                check(path, path.parent, link)
        elif path.suffix == ".md":
            for link in MARKDOWN_LINK.findall(path.read_text(encoding="utf-8")):
                url = urlsplit(link.strip("<>"))
                if not url.scheme and not url.netloc and url.path:
                    check(path, path.parent, unquote(url.path))

    report = study / "report"
    with (report / "repositories.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            for field in ("manifest", "result"):
                check(report / "repositories.csv", report, row[field])
    with (report / "barriers.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            for link in row["evidence"].split(" | "):
                check(report / "barriers.csv", study, link, allow_source=True)
    for name in ("report/diagnostic-groups.json", "report/rq4-summary.json", "inputs/rq4-cases.json",
                 "inputs/rq2-review/case-index.json", "inputs/rq3-review/reviewer-a.json",
                 "inputs/rq3-review/reviewer-b.json", "inputs/rq3-review/adjudications.json"):
        path = study / name
        base = report if name == "report/diagnostic-groups.json" else study
        for link in review_links(read_json(path)):
            check(path, base, link, allow_source=True)
    for path in sorted((study / "inputs/rq4-interventions").glob("*.json")):
        for link in review_links(read_json(path)):
            check(path, study, link, allow_source=True)

    sampling = read_json(study / "inputs/sampling.json")
    frozen = read_json(study / "inputs/frozen-sample.json")
    for name, expected in (
        (FRAME, sampling["frame_sha256"]), ("Study/inputs/queue.jsonl", sampling["queue_sha256"]),
        ("Study/inputs/eligibility-ledger.csv", frozen["ledger_sha256"]),
    ):
        require(digest(project / name) == expected, f"Frozen input checksum mismatch: {name}")
    return counts


def build_archive(archive):
    require(archive.suffix.lower() == ".zip", "Archive output must have a .zip extension")
    paths = payload(PROJECT)
    check_evidence(PROJECT, paths)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".replication-", suffix=".zip", dir=archive.parent,
                                     delete=False) as file:
        temporary = Path(file.name)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as package:
            for path in sorted(paths):
                package.write(path, path.relative_to(PROJECT).as_posix())
        temporary.replace(archive)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Packed {len(paths)} files into {archive}")
    print(f"SHA-256 {digest(archive)}")


def regenerate_reports(study):
    for command, names in REPORT_OUTPUTS.items():
        original = {name: (study / "report" / name).read_bytes() for name in names}
        subprocess.run([sys.executable, "-B", "study.py", command], cwd=study, check=True)
        for name, data in original.items():
            require((study / "report" / name).read_bytes() == data, f"Regenerated report differs: {name}")


def verify_archive(archive):
    with tempfile.TemporaryDirectory(prefix="cois-replication-") as directory:
        project = Path(directory)
        with zipfile.ZipFile(archive) as package:
            names = set()
            for entry in package.infolist():
                name = PurePosixPath(entry.filename)
                require(name.as_posix() == entry.filename and not name.is_absolute() and ".." not in name.parts
                        and not any(char in entry.filename for char in "\\:")
                        and stat.S_ISREG(entry.external_attr >> 16),
                        f"Unsafe archive entry: {entry.filename!r}")
                require(entry.filename.casefold() not in names, f"Duplicate ZIP entry: {entry.filename}")
                names.add(entry.filename.casefold())
            package.extractall(project)  # ZipFile verifies CRC when it reads each file to completion.
            packaged = {project / entry.filename for entry in package.infolist()}
        expected = payload(project)
        require(packaged == expected,
                f"Archive selection mismatch: {len(packaged - expected)} unexpected, "
                f"{len(expected - packaged)} missing entries")
        counts = check_evidence(project, expected)
        regenerate_reports(project / "Study")
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                       cwd=project / "Study", check=True)
        print(f"Verified CRC and package selection for {len(packaged)} entries, "
              f"{counts['packaged']} local references and {counts['pinned_source']} pinned source citations")
        print(f"Regenerated {sum(map(len, REPORT_OUTPUTS.values()))} files byte-for-byte")
    print(f"SHA-256 {digest(archive)}")


def fetch_sources(keys):
    from sample import REPOSITORY_NAME, checkout_candidate

    cache = STUDY / ".cache"
    (cache / "checkouts").mkdir(parents=True, exist_ok=True)
    for key in keys:
        manifest = read_json(STUDY / "inputs/manifests" / f"{valid_key(key)}.json")
        repository = manifest["repository"]
        require(manifest["key"] == key and COMMIT.fullmatch(manifest["commit"])
                and REPOSITORY_NAME.fullmatch(repository) and manifest["url"] == f"https://github.com/{repository}",
                f"Source manifest is invalid: {key}")
        checkout = checkout_candidate(cache, manifest)
        print(f"{checkout.relative_to(STUDY)}  {manifest['commit']}")


def verify_image(image):
    expected = read_json(STUDY / "environment/study-image.json")
    with tarfile.open(image, "r:") as package:
        members = {entry.name.removeprefix("./"): entry for entry in package.getmembers() if entry.isfile()}

        def json_entry(name):
            with package.extractfile(members[name]) as file:
                return json.load(file)

        def verify_blob(descriptor):
            value = descriptor["digest"]
            require(SHA256.fullmatch(value), f"OCI descriptor has an invalid digest: {value!r}")
            name = "blobs/sha256/" + value.removeprefix("sha256:")
            member = members[name]
            require(member.size == descriptor["size"], f"OCI blob size mismatch: {name}")
            with package.extractfile(member) as file:
                actual = hashlib.file_digest(file, "sha256").hexdigest()
            require(value == f"sha256:{actual}", f"OCI blob digest mismatch: {name}")
            return name

        require(json_entry("oci-layout")["imageLayoutVersion"] == "1.0.0", "Unsupported OCI layout")
        index_entry = next(item for item in json_entry("index.json")["manifests"]
                           if item["digest"] == expected["image_index_digest"])
        index = json_entry(verify_blob(index_entry))
        manifest_entry = next(item for item in index["manifests"]
                              if item["digest"] == expected["image_manifest_digest"])
        manifest = json_entry(verify_blob(manifest_entry))
        configuration = json_entry(verify_blob(manifest["config"]))
        require(f"{configuration['os']}/{configuration['architecture']}" == expected["platform"],
                "OCI platform differs from the recorded study image")
        for descriptor in manifest["layers"]:
            verify_blob(descriptor)
    print(f"Verified OCI index {expected['image_index_digest']}")
    print(f"Verified {expected['platform']} manifest {expected['image_manifest_digest']}, "
          f"configuration and {len(manifest['layers'])} layers")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "verify"):
        commands.add_parser(name).add_argument("--archive", type=Path, default=DEFAULT_ZIP)
    commands.add_parser("verify-image").add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    commands.add_parser("fetch").add_argument("keys", nargs="+")
    options = parser.parse_args(argv)
    try:
        if options.command == "build":
            build_archive(options.archive)
        elif options.command == "verify":
            verify_archive(options.archive)
        elif options.command == "verify-image":
            verify_image(options.image)
        else:
            fetch_sources(options.keys)
    except (KeyError, OSError, StopIteration, TypeError, ValueError, subprocess.SubprocessError,
            tarfile.TarError, zipfile.BadZipFile) as error:
        print(f"Replication {options.command} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
