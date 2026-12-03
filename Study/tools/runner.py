#!/usr/bin/env python3
"""Run a pinned repository's existing CTest suite in the Debian study guest."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


MODES = {"baseline": None, "asan": "address", "ubsan": "undefined"}
BASE_FLAGS = "-O1 -g -fno-omit-frame-pointer"
BUILD_LINE = re.compile(r"^\[\d+/\d+\] (.+)$")
COMPILER = re.compile(r"^(?:clang(?:\+\+)?|cc|gcc|g\+\+|c\+\+)(?:-\d+)?$")
START = re.compile(r"^\s*Start\s+(\d+):\s+(.+?)\s*$")
TEST_LINE = re.compile(r"^\s*(\d+):\s*(.*)$")
SAN_ERROR = re.compile(r"\bERROR: (AddressSanitizer|LeakSanitizer): (.+)")
UB_ERROR = re.compile(r"^(.*?):(\d+)(?::(\d+))?:\s*runtime error: (.+)")
SOURCE_SITE = re.compile(r"([^\s:]+\.(?:c|h|cc|cpp|cxx|hpp)):(\d+)(?::(\d+))?")
VARIANT_FLAG = re.compile(r"\s*-fsanitize=(?:address|undefined)\b|\s*-fno-sanitize-recover=undefined\b")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_json(destination, data):
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(destination)


def inventory_from_output(output):
    """Find CTest's JSON object even when CTestCustom adds a banner."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?m)^\s*\{", output):
        try:
            inventory, _ = decoder.raw_decode(output, output.find("{", match.start(), match.end()))
        except json.JSONDecodeError:
            continue
        if isinstance(inventory, dict) and inventory.get("kind") == "ctestInfo":
            tests = inventory.get("tests")
            if isinstance(tests, list) and all(
                isinstance(test, dict) and isinstance(test.get("name"), str) for test in tests
            ):
                return inventory
    raise ValueError("No CTest JSON test inventory found")


def normalize_inventory(inventory, work):
    def normalize(value):
        if isinstance(value, str):
            value = value.replace(str(work), "<work>")
            if re.match(r"^-DCMAKE_(?:C|CXX|EXE_LINKER|SHARED_LINKER|MODULE_LINKER)_FLAGS=", value):
                value = VARIANT_FLAG.sub("", value).rstrip()
            return value
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items() if key != "backtrace"}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    return sorted((normalize(test) for test in inventory["tests"]), key=lambda test: test["name"])


def effective_sanitizers(arguments):
    enabled = set()
    for word in arguments:
        if word.startswith("-fsanitize="):
            enabled.update(word.partition("=")[2].split(","))
        elif word.startswith("-fno-sanitize="):
            disabled = word.partition("=")[2].split(",")
            if "all" in disabled:
                enabled.clear()
            else:
                enabled.difference_update(disabled)
    return enabled


def instrumentation(log, mode):
    """Verify C/C++ compiler and linker flags in the verbose Ninja commands."""
    expected = MODES[mode]
    totals = {"compile": 0, "link": 0}
    matched = {"compile": 0, "link": 0}
    assembly_commands = 0
    with log.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            build_line = BUILD_LINE.match(line)
            if not build_line:
                continue
            try:
                words = shlex.split(build_line[1])
            except ValueError:
                continue
            for index, word in enumerate(words):
                if not COMPILER.fullmatch(Path(word).name):
                    continue
                args = words[index+1:]
                for separator in ("&&", ";", "||"):
                    if separator in args:
                        args = args[:args.index(separator)]
                if "-o" not in args or "-E" in args:
                    continue
                phase = "compile" if "-c" in args else "link"
                if phase == "compile":
                    language_args = [args[index + 1] for index, arg in enumerate(args[:-1]) if arg == "-x"]
                    language = language_args[-1] if language_args else None
                    source = args[args.index("-c") + 1:]
                    assembly = language in {"assembler", "assembler-with-cpp"} or (
                        language in {None, "none"} and len(source) == 1
                        and Path(source[0]).suffix.lower() in {".s", ".sx", ".asm"}
                    )
                    if assembly:
                        assembly_commands += 1
                        break
                totals[phase] += 1
                active = effective_sanitizers(args)
                if (expected in active if expected is not None else not active):
                    matched[phase] += 1
                break
    return {
        "expected": expected,
        "compile_commands": totals["compile"],
        "link_commands": totals["link"],
        "matching_compile_commands": matched["compile"],
        "matching_link_commands": matched["link"],
        "assembly_commands": assembly_commands,
        "verified": all(totals[key] > 0 and matched[key] == totals[key] for key in totals),
    }


def diagnostics(log, source):
    """Summarize diagnostics from ordinary test output and link to original logs."""
    by_index = {}
    events = []
    current = None
    source_prefix = str(source) + "/"

    def site(event, path, line, column):
        if path.startswith(source_prefix):
            path = path.removeprefix(source_prefix)
        elif path.startswith("/"):
            return
        event.update(path=path, line=int(line), column=int(column) if column else None)

    with log.open(encoding="utf-8", errors="replace") as stream:
        for log_line, text in enumerate(stream, start=1):
            start = START.match(text)
            if start:
                by_index[start[1]] = start[2]
            test_line = TEST_LINE.match(text)
            if not test_line:
                continue
            test_index, message = test_line.groups()
            message = message.lstrip("# ").strip()
            ub = UB_ERROR.match(message)
            sanitizer = SAN_ERROR.search(message)
            if ub or sanitizer:
                name = by_index.get(test_index)
                if ub:
                    path, line, column, description = ub.groups()
                    category = re.split(r"\s+(?:0x[0-9a-fA-F]+|-?\d+)(?:\b|$)", description, maxsplit=1)[0]
                    current = {"kind": "ubsan", "category": category, "test": name,
                               "path": None, "line": None, "column": None, "log_line": log_line}
                    site(current, path, line, column)
                else:
                    engine, detail = sanitizer.groups()
                    kind = "lsan" if engine == "LeakSanitizer" else "asan"
                    category = "memory leak" if kind == "lsan" else detail.split()[0]
                    current = {"kind": kind, "category": category, "test": name,
                               "path": None, "line": None, "column": None, "log_line": log_line}
                events.append(current)
            elif (
                current is not None and current["path"] is None
                and current["test"] == by_index.get(test_index)
                and log_line - current["log_line"] <= 80
            ):
                for location in SOURCE_SITE.finditer(message):
                    site(current, *location.groups())
                    if current["path"]:
                        break

    for event in events:
        # A source site and named test are necessary to corroborate a diagnostic.
        event["signature"] = None
        if event["path"] and event["test"]:
            key = [event[key] for key in ("kind", "category", "test", "path", "line", "column")]
            event["signature"] = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    return events


def junit_counts(path, planned):
    if not path.is_file():
        return {"passed": None, "failed": None, "skipped": None, "missing": planned, "complete": False}
    try:
        entries = ET.parse(path).findall(".//testcase")
    except ET.ParseError:
        return {"passed": None, "failed": None, "skipped": None, "missing": planned, "complete": False}
    passed = failed = skipped = 0
    observed = []
    for entry in entries:
        observed.append(entry.get("name", ""))
        if entry.find("skipped") is not None or entry.get("status") in {"notrun", "disabled", "skipped"}:
            skipped += 1
        elif entry.find("failure") is not None or entry.find("error") is not None:
            failed += 1
        else:
            passed += 1
    return {
        "passed": passed, "failed": failed, "skipped": skipped,
        "missing": sorted(set(planned) - set(observed)),
        "complete": sorted(observed) == sorted(planned) and skipped == 0 and bool(planned),
    }


def fetched_revisions(build):
    revisions = {}
    for source in sorted((build / "_deps").glob("*-src")):
        if (source / ".git").exists():
            git = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"],
                                 capture_output=True, text=True, timeout=30)
            if git.returncode == 0:
                revisions[source.name.removesuffix("-src")] = git.stdout.strip()
    return revisions


class Runner:
    def __init__(self, options, manifest):
        self.options = options
        self.manifest = manifest
        self.checkout = options.checkout.resolve(strict=True)
        self.output = options.output.resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        if self.output.is_relative_to(self.checkout) or self.checkout.is_relative_to(self.output):
            raise ValueError("The output directory must be separate from the checkout")
        self.result_path = self.output / "result.json"
        self.relative_source = Path(self.manifest.get("source_dir") or ".")
        source = (self.checkout / self.relative_source).resolve(strict=True)
        if self.relative_source.is_absolute() or not source.is_relative_to(self.checkout):
            raise ValueError("Manifest source_dir must resolve inside the checkout")
        if not (source / "CMakeLists.txt").is_file():
            raise ValueError("Manifest source_dir has no CMakeLists.txt")
        self.recipe = self.manifest.get("recipe", {})
        self.cmake_args = self.manifest.get("cmake_args", []) + self.recipe.get("cmake_args", [])
        if not isinstance(self.cmake_args, list) or any(
            not isinstance(arg, str) or not re.fullmatch(r"-D[^\s=:]+(?::[A-Za-z]+)?=.*", arg, re.S)
            for arg in self.cmake_args
        ):
            raise ValueError("Manifest cmake_args must be a list of -Dname=value options")
        self.packages = self.recipe.get("packages", [])
        self.targets = self.recipe.get("targets", [])
        self.test_directory = Path(self.recipe.get("test_dir", "."))
        if self.test_directory.is_absolute() or ".." in self.test_directory.parts:
            raise ValueError("The CTest directory must be inside the build directory")
        submodules = self.recipe.get("submodules", "recursive")
        if submodules not in ("direct", "recursive"):
            raise ValueError("Submodule scope must be direct or recursive")
        self.submodule_flags = ["--recursive"] if submodules == "recursive" else []
        self.docker_image = None
        if any(not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name) for name in self.packages):
            raise ValueError("Invalid Debian package name in the build recipe")
        if any(not re.fullmatch(r"[A-Za-z0-9_+.][A-Za-z0-9_+./-]*", name) for name in self.targets):
            raise ValueError("Invalid target name in the build recipe")
        expected = self.manifest["commit"]
        if not re.fullmatch(r"[0-9a-f]{40}", expected):
            raise ValueError("Manifest commit must be a full Git SHA")
        git = ["git", "-c", f"safe.directory={self.checkout}", "-C", str(self.checkout)]
        head = subprocess.check_output([*git, "rev-parse", "HEAD"], timeout=30, text=True).strip()
        if expected != head:
            raise ValueError(f"Checkout commit {head} does not match manifest commit {expected}")
        dirty = subprocess.check_output(
            [*git, "status", "--porcelain", "--ignore-submodules=all"], timeout=120, text=True,
        )
        if dirty.strip() and not self.crlf_only_difference(git, dirty):
            raise ValueError("The pinned checkout must have a clean working tree")
        self.settings = {
            "configure_timeout": options.configure_timeout, "build_timeout": options.build_timeout,
            "test_timeout": options.test_timeout, "suite_timeout": options.suite_timeout,
            "build_jobs": options.build_jobs, "repetitions": 3, "build_attempts": 3,
            "c_compiler": options.clang, "cxx_compiler": options.clangxx,
            "build_type": "Debug", "generator": "Ninja", "base_flags": BASE_FLAGS,
            "image": options.image, "image_digest": options.image_digest,
            "dependency_setup": "Debian image, pinned recipes, and upstream dependencies",
            "cmake_policy_version_minimum": "3.5",
        }
        if self.recipe.get("guest_user"):
            self.settings["guest_user"] = pwd.getpwuid(os.geteuid()).pw_name
        if options.trial_reference:
            self.reference = json.loads(options.trial_reference.read_text(encoding="utf-8"))
            if (
                self.reference["commit"] != expected
                or self.reference["image_digest"] != options.image_digest
                or not self.reference["normalized_inventory"]
            ):
                raise ValueError("Trial requires a matching pinned baseline inventory and image")
            self.settings.update(repetitions=1, build_attempts=1, trial_mode=options.trial_mode,
                                 trial_reference=self.reference)
        self.state = {}

    def crlf_only_difference(self, git, dirty):
        """Tolerate line-ending normalization differences between host and guest Git.

        A pinned checkout may contain blobs whose CRLF content disagrees with the
        repository's own .gitattributes rules.  Host and guest Git then disagree
        about whether the tree is clean even though no content changed.  Only
        modified tracked files whose diff is empty when CR-at-EOL is ignored are
        accepted; untracked, deleted, renamed, or real modifications still fail.
        """
        lines = [line for line in dirty.splitlines() if line.strip()]
        if not lines or any(line[:2] != " M" for line in lines):
            return False
        diff = subprocess.run(
            [*git, "diff", "--ignore-cr-at-eol", "--quiet", "--ignore-submodules=all"],
            timeout=60,
        )
        return diff.returncode == 0

    def save(self):
        write_json(self.result_path, self.state)

    def compact_logs(self):
        def log_records(value):
            if isinstance(value, dict):
                if isinstance(value.get("log"), str):
                    yield value
                for item in value.values():
                    yield from log_records(item)
            elif isinstance(value, list):
                for item in value:
                    yield from log_records(item)

        canonical = {}
        duplicates = {}
        for record in log_records(self.state):
            name = record["log"]
            if name in duplicates:
                record["log"] = duplicates[name]
                continue
            path = self.output / name
            if not path.is_file():
                continue
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            first = canonical.setdefault(digest, name)
            if name != first:
                record["log"] = duplicates[name] = first
        self.save()
        for name in duplicates:
            (self.output / name).unlink()

    def prepare(self):
        if self.result_path.exists():
            self.state = json.loads(self.result_path.read_text(encoding="utf-8"))
            if self.state["manifest"] != self.manifest or self.state["settings"] != self.settings:
                raise ValueError("Existing output uses a different manifest or runner settings")
        else:
            self.state = {
                "schema_version": 1, "repository": self.manifest["repository"],
                "url": self.manifest["url"], "commit": self.manifest["commit"],
                "manifest": self.manifest, "settings": self.settings,
                "state": "running", "started_at": utc_now(), "baseline_passed": None, "modes": {},
            }
            self.save()

    def relative(self, path):
        return path.relative_to(self.output).as_posix()

    def environment(self, home, temporary, mode="baseline"):
        env = {
            "PATH": "/usr/lib/llvm-23/bin:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(home), "TMPDIR": str(temporary),
            "LC_ALL": "C", "TZ": "UTC", "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
            "XDG_CACHE_HOME": str(self.scratch / "dependency-cache"),
        }
        if self.recipe.get("docker"):
            username = pwd.getpwuid(os.getuid()).pw_name
            env.update(USER=username, LOGNAME=username, PATH="/usr/sbin:/sbin:" + env["PATH"])
            if self.docker_image:
                env["OPENSSH_SERVER_IMAGE"] = self.docker_image
        if mode == "asan":
            env["ASAN_OPTIONS"] = "detect_leaks=1:halt_on_error=1"
        elif mode == "ubsan":
            env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"
        return env

    def command(self, command, log, timeout, env, cwd=None):
        started = time.monotonic()
        timed_out = False
        with log.open("w", encoding="utf-8") as stream:
            stream.write("$ " + shlex.join(command) + "\n")
            stream.flush()
            with subprocess.Popen(
                command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                env=env, start_new_session=True,
            ) as process:
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                finally:
                    # Clean up children left in the process group by the build or suite.
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            if timed_out:
                stream.write(f"\nRunner timed out after {timeout} seconds.\n")
        return {
            "exit_code": process.returncode,
            "status": "timeout" if timed_out else ("passed" if process.returncode == 0 else "failed"),
            "duration_seconds": round(time.monotonic() - started, 3),
            "log": self.relative(log),
        }

    def prepare_source(self):
        self.staged_source = self.scratch / "source"
        subprocess.run(
            ["cp", "-a", "--reflink=auto", "--no-preserve=ownership",
             str(self.checkout), str(self.staged_source)],
            check=True, timeout=self.options.build_timeout,
        )
        git = ["git", "-C", str(self.staged_source)]
        gitmodules = (self.staged_source / ".gitmodules").is_file()
        if not (self.packages or gitmodules or self.recipe.get("history")):
            return True

        home = self.scratch / "dependency-home"
        temporary = self.scratch / "dependency-tmp"
        home.mkdir()
        temporary.mkdir()
        env = self.environment(home, temporary)
        setups = self.state.setdefault("dependency_attempts", [])
        directory = self.output / "dependencies"
        directory.mkdir(exist_ok=True)
        attempt = {}
        setups.append(attempt)
        number = len(setups)
        if self.packages:
            apt_env = {**env, "DEBIAN_FRONTEND": "noninteractive", "PATH": "/usr/sbin:" + env["PATH"]}
            for label, command in (
                ("apt-update", ["apt-get", "update"]),
                ("apt-install", ["apt-get", "install", "--yes", "--no-install-recommends",
                                 "--no-remove", *self.packages]),
                ("apt-versions", ["dpkg-query", "-W", *self.packages]),
            ):
                result = self.command(command, directory / f"{label}-{number}.log",
                                      self.options.configure_timeout, apt_env)
                attempt[label] = result
                self.save()
                if result["status"] != "passed":
                    return False
        if self.recipe.get("docker") and not self.prepare_docker(attempt, directory, number, env):
            return False
        if self.recipe.get("history"):
            shallow = subprocess.check_output([*git, "rev-parse", "--is-shallow-repository"],
                                              text=True, env=env, timeout=30).strip() == "true"
            command = [*git, "fetch", "--tags", *(["--unshallow"] if shallow else []),
                       self.manifest["url"]]
            result = self.command(command, directory / f"history-{number}.log",
                                  self.options.configure_timeout, env)
            attempt["history"] = result
            self.save()
            if result["status"] != "passed":
                return False
        if not gitmodules:
            return True
        origin = subprocess.run([*git, "remote", "get-url", "origin"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=env, timeout=30)
        if origin.returncode:
            subprocess.run([*git, "remote", "add", "origin", self.manifest["url"]],
                           check=True, env=env, timeout=30)
        update = self.command(
            [*git, "submodule", "update", "--init", *self.submodule_flags,
             "--jobs", str(self.options.build_jobs)],
            directory / f"submodules-{number}.log",
            self.options.configure_timeout, env,
        )
        status = subprocess.run(
            [*git, "submodule", "status", *self.submodule_flags],
            check=False, capture_output=True, timeout=60, text=True, env=env,
        )
        attempt.update(submodules=update, gitlinks=status.stdout.splitlines())
        self.save()
        return status.returncode == 0 and not any(
            line.startswith(("+", "U")) for line in status.stdout.splitlines()
        )

    def prepare_docker(self, attempt, directory, number, env):
        """Start the upstream suite's Docker fixture service inside this guest."""
        daemon_log = directory / f"docker-{number}.log"
        command = ["dockerd", "--host", "unix:///var/run/docker.sock", "--storage-driver", "vfs"]
        with daemon_log.open("w") as output:
            daemon = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                                      start_new_session=True, env=env)
        Path("/run/sshd").mkdir(parents=True, exist_ok=True)
        for _ in range(30):
            server = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                    capture_output=True, text=True, env=env, timeout=10)
            if server.returncode == 0:
                attempt["docker"] = {"version": server.stdout.strip(), "log": self.relative(daemon_log)}
                break
            if daemon.poll() is not None:
                attempt["docker"] = {"status": "failed", "log": self.relative(daemon_log)}
                return False
            time.sleep(1)
        else:
            attempt["docker"] = {"status": "timeout", "log": self.relative(daemon_log)}
            return False
        image = self.recipe["docker"].get("openssh_server_image")
        if image:
            pull = self.command(["docker", "pull", image], directory / f"docker-pull-{number}.log",
                                self.options.configure_timeout, env)
            attempt["docker"]["pull"] = pull
            if pull["status"] == "passed":
                self.docker_image = image
        self.save()
        return True

    def collect(self, mode, record, directory, expected_inventory, single_trial=False):
        directory.mkdir(parents=True, exist_ok=True)
        flag = MODES[mode]
        mode_flags = BASE_FLAGS + (f" -fsanitize={flag}" if flag else "")
        if mode == "ubsan":
            mode_flags += " -fno-sanitize-recover=undefined"
        with tempfile.TemporaryDirectory(prefix=f"{mode}-", dir=self.scratch) as scratch:
            work = Path(scratch)
            source = work / "source"
            build = work / "build"
            home, temporary = work / "home", work / "tmp"
            env = self.environment(home, temporary)
            for attempt in range(1, (1 if single_trial else 3) + 1):
                for path in (source, build, home, temporary):
                    if path.exists():
                        shutil.rmtree(path)
                subprocess.run(["cp", "-a", "--reflink=auto", str(self.staged_source), str(source)],
                               check=True, timeout=self.options.build_timeout)
                home.mkdir()
                temporary.mkdir()
                build_attempt = {"attempt": attempt}
                record["builds"].append(build_attempt)
                configure = [
                    "cmake", "-S", str(source / self.relative_source), "-B", str(build),
                    "-G", "Ninja", "-DBUILD_TESTING=ON", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
                    *(arg.replace("@BUILD_DIR@", str(build)) for arg in self.cmake_args),
                    f"-DCMAKE_C_COMPILER={self.options.clang}",
                    f"-DCMAKE_CXX_COMPILER={self.options.clangxx}",
                    "-DCMAKE_BUILD_TYPE=Debug", "-DCMAKE_EXPORT_COMPILE_COMMANDS=OFF",
                    f"-DCMAKE_C_FLAGS={mode_flags}", f"-DCMAKE_CXX_FLAGS={mode_flags}",
                ]
                build_attempt["configure"] = self.command(
                    configure, directory / f"configure-{attempt}.log",
                    self.options.configure_timeout, env, work,
                )
                self.save()
                if build_attempt["configure"]["status"] != "passed":
                    continue
                build_log = directory / f"build-{attempt}.log"
                build_attempt["build"] = self.command(
                    ["cmake", "--build", str(build), "--parallel", str(self.options.build_jobs), "--verbose",
                     *(["--target", *self.targets] if self.targets else [])],
                    build_log, self.options.build_timeout, env, work,
                )
                self.save()
                if build_attempt["build"]["status"] == "passed":
                    break
            else:
                record["status"] = "blocked"
                record["barrier_phase"] = "build" if "build" in build_attempt else "configure"
                return None

            record["instrumentation"] = instrumentation(build_log, mode)
            record["fetched_git_revisions"] = fetched_revisions(build)
            if not record["instrumentation"]["verified"]:
                record["status"] = "instrumentation_unverified"
                record["barrier_phase"] = "build"
                return None

            raw_inventory = directory / "inventory-output.log"
            inventory_result = self.command(
                ["ctest", "--test-dir", str(build / self.test_directory), "--show-only=json-v1"],
                raw_inventory, self.options.test_timeout, env, work,
            )
            record["discovery"] = inventory_result
            try:
                if inventory_result["status"] != "passed":
                    raise ValueError("CTest inventory command did not complete")
                inventory = inventory_from_output(raw_inventory.read_text(encoding="utf-8", errors="replace"))
            except ValueError as error:
                record["status"] = "blocked"
                record["barrier_phase"] = "inventory"
                record["reason"] = str(error)
                return None

            inventory_path = directory / "inventory.json"
            write_json(inventory_path, inventory)
            raw_inventory.unlink()
            del inventory_result["log"]
            normalized = normalize_inventory(inventory, work)
            names = [test["name"] for test in inventory["tests"]]
            record["inventory"] = {"path": self.relative(inventory_path), "tests": len(names)}
            if not names or len(set(names)) != len(names):
                record["status"] = "blocked"
                record["barrier_phase"] = "inventory"
                record["reason"] = "Empty or ambiguous CTest inventory"
                return None
            if expected_inventory is not None and normalized != expected_inventory:
                record["status"] = "inventory_mismatch"
                record["barrier_phase"] = "inventory"
                return normalized

            # Restore the specimen's exact work paths before each repeated suite.
            if not single_trial:
                snapshot = work / "snapshot"
                snapshot.mkdir()
                for path in (source, build):
                    subprocess.run(["cp", "-a", "--reflink=auto", str(path), str(snapshot / path.name)],
                                   check=True, timeout=self.options.build_timeout)
            for number in range(1, (1 if single_trial else 3) + 1):
                for path in (home, temporary):
                    shutil.rmtree(path)
                    path.mkdir()
                if number > 1:
                    for path in (source, build):
                        shutil.rmtree(path)
                        subprocess.run(["cp", "-a", "--reflink=auto", str(snapshot / path.name), str(path)],
                                       check=True, timeout=self.options.build_timeout)
                test_log = directory / f"test-{number}.log"
                junit = directory / f"test-{number}.xml"
                test_env = self.environment(home, temporary, mode)
                outcome = self.command(
                    ["ctest", "--test-dir", str(build / self.test_directory), "--parallel", "1", "--no-tests=error",
                     "--timeout", str(self.options.test_timeout), "--verbose", "--output-junit", str(junit)],
                    test_log, self.options.suite_timeout, test_env, work,
                )
                outcome.update(
                    run=number, junit=self.relative(junit) if junit.is_file() else None,
                    counts=junit_counts(junit, names), diagnostics=diagnostics(test_log, source),
                )
                if outcome["status"] == "passed" and not outcome["counts"]["complete"]:
                    outcome["status"] = "incomplete"
                elif outcome["status"] == "passed" and outcome["diagnostics"]:
                    outcome["status"] = "diagnostic"
                record["runs"].append(outcome)
                self.save()

            status = "passed" if all(item["status"] == "passed" for item in record["runs"]) else "failed"
            record["status"] = status
            return normalized

    def mode(self, mode, baseline_inventory):
        modes = self.state["modes"]
        previous = modes.get(mode)
        if previous and previous.get("complete"):
            return previous
        interrupted = [] if not previous else previous.pop("interrupted", []) + [previous]
        number = len(interrupted) + 1
        record = {"status": "running", "complete": False, "builds": [], "runs": [],
                  "interrupted": interrupted}
        modes[mode] = record
        directory = self.output / mode / f"attempt-{number}"
        self.save()
        normalized = self.collect(mode, record, directory, baseline_inventory)
        if normalized is not None and record["runs"]:
            record["normalized_inventory"] = normalized
        if mode != "baseline" and any(run["diagnostics"] for run in record["runs"]):
            confirmation = {"status": "running", "builds": [], "runs": []}
            record["confirmation"] = confirmation
            self.save()
            inventory = self.collect(mode, confirmation, directory / "confirmation",
                                     baseline_inventory, single_trial=True)
            if inventory is not None and confirmation["runs"]:
                confirmation["normalized_inventory"] = inventory
            initial = {item["signature"] for run in record["runs"] for item in run["diagnostics"]
                       if item["signature"]}
            repeated = {item["signature"] for run in confirmation["runs"] for item in run["diagnostics"]
                        if item["signature"]}
            confirmation["matching_signatures"] = sorted(initial & repeated)
        record["complete"] = True
        self.save()
        return record

    def run(self):
        with (self.output / ".runner.lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.prepare()
            if self.state["state"] == "finished":
                return
            with tempfile.TemporaryDirectory(prefix="cois-study-") as scratch:
                self.scratch = Path(scratch)
                if self.options.trial_reference:
                    self.run_trial()
                else:
                    self.run_modes()

    def run_trial(self):
        mode = self.options.trial_mode
        record = {"status": "blocked", "barrier_phase": "dependencies", "builds": [], "runs": []}
        self.state["modes"] = {mode: record}
        if self.prepare_source():
            record.pop("barrier_phase")
            inventory = self.collect(mode, record, self.output / mode,
                                     self.reference["normalized_inventory"], single_trial=True)
            if inventory is not None:
                record["normalized_inventory"] = inventory
        record["complete"] = True
        self.state["state"] = "finished"
        self.state["finished_at"] = utc_now()
        self.compact_logs()

    def run_modes(self):
        if self.prepare_source():
            baseline = self.mode("baseline", None)
        else:
            baseline = {"status": "blocked", "barrier_phase": "dependencies", "complete": True,
                        "runs": [], "builds": [], "reason": "Dependency setup could not be completed"}
            self.state["modes"]["baseline"] = baseline
        self.state["baseline_passed"] = baseline["status"] == "passed"
        if self.state["baseline_passed"]:
            for mode in ("asan", "ubsan"):
                self.mode(mode, baseline["normalized_inventory"])
        else:
            for mode in ("asan", "ubsan"):
                self.state["modes"][mode] = {
                    "status": "not_run", "complete": True, "reason": "Baseline did not pass",
                    "builds": [], "runs": [],
                }
        self.state["state"] = "finished"
        self.state["finished_at"] = utc_now()
        self.compact_logs()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--configure-timeout", type=int, default=240)
    parser.add_argument("--build-timeout", type=int, default=900)
    parser.add_argument("--test-timeout", type=int, default=120)
    parser.add_argument("--suite-timeout", type=int, default=600)
    parser.add_argument("--build-jobs", type=int, default=2)
    parser.add_argument("--clang", default="/usr/bin/clang-23")
    parser.add_argument("--clangxx", default="/usr/bin/clang++-23")
    parser.add_argument("--image", default="direct Linux invocation")
    parser.add_argument("--image-digest")
    parser.add_argument("--guest-loopback", action="store_true")
    parser.add_argument("--trial-mode", choices=("asan", "ubsan"))
    parser.add_argument("--trial-reference", type=Path, help="pinned baseline inventory for one fresh trial")
    options = parser.parse_args(argv)
    if bool(options.trial_mode) != bool(options.trial_reference):
        parser.error("--trial-mode and --trial-reference must be supplied together")
    if any(getattr(options, name) < 1 for name in (
        "configure_timeout", "build_timeout", "test_timeout", "suite_timeout", "build_jobs"
    )):
        parser.error("Timeouts and build jobs must be positive")
    if sys.platform != "linux":
        parser.error("Run the test runner in a Linux guest")
    if options.guest_loopback:
        hosts = Path("/etc/hosts")
        if not any(line.split()[:2] == ["::1", "localhost"]
                   for line in hosts.read_text().splitlines()):
            with hosts.open("a") as stream:
                stream.write("\n::1 localhost ip6-localhost ip6-loopback\n")
    try:
        manifest = json.loads(options.manifest.read_text(encoding="utf-8"))
        requested_user = manifest.get("recipe", {}).get("guest_user")
        if requested_user:
            account = pwd.getpwnam(requested_user)
            if os.geteuid() != account.pw_uid:
                os.initgroups(account.pw_name, account.pw_gid)
                os.setgid(account.pw_gid)
                os.setuid(account.pw_uid)
        runner = Runner(options, manifest)
        runner.run()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(f"Runner error: {error}", file=sys.stderr)
        return 1
    print(runner.result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
