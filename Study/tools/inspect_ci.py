#!/usr/bin/env python3
"""Read pinned GitHub Actions files to classify configured sanitizer testing."""

from __future__ import annotations

import argparse
import copy
import itertools
import json
import posixpath
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


MAX_FILE = 512_000
MAX_MATRIX = 192
WORKSPACE = "/__study_checkout__"
SANITIZERS = {"asan": "address", "ubsan": "undefined"}
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
SHELL_VAR = re.compile(r"\$\{([a-zA-Z_][a-zA-Z_0-9]*|[0-9]+)\}|\$([a-zA-Z_][a-zA-Z_0-9]*|[0-9]+)(?![a-zA-Z_0-9])")
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
SAN_FLAG = re.compile(r"(?<![A-Za-z0-9_-])-fsanitize=([A-Za-z0-9_,\-]+)", re.I)
SAN_OFF = re.compile(r"(?<![A-Za-z0-9_-])-fno-sanitize=([A-Za-z0-9_,\-]+)", re.I)
CMAKE_OPTION = re.compile(r"-D([A-Za-z_][A-Za-z_0-9]*)(?::[A-Z]+)?=(.*)")
FUZZ = re.compile(r"(?:\b|_)fuzz(?:ing|ers?)?(?:\b|_)|cifuzz|oss[ _-]?fuzz|libfuzzer", re.I)
TEST_TARGET = re.compile(r"^(?:test(?:s|ing)?|check|check[-_].*|test[-_].*|unit[-_]?tests?)$", re.I)
SAN_WORD = re.compile(r"\basan\b|\bubsan\b|address[ _-]?sanitizer|undefined[ _-]?behavior[ _-]?sanitizer|saniti[sz]ers?", re.I)
OPAQUE_CHECK = re.compile(r"\bci\b|\bbuild\b|\btest\b|saniti[sz]er|asan|ubsan", re.I)
COMMAND_SCAN = re.compile(r"^(?:(?:if|then|do|else)\s+)?(?:time\s+|exec\s+)?[\w./$-]+")


def mapping(value):
    return value if isinstance(value, dict) else {}


def scalar(value):
    if isinstance(value, bool):
        return str(value).lower()
    return "" if value is None else str(value)


def match_env(text, values):
    def replace(match):
        name = match.group(1) or match.group(2)
        return scalar(values[name]) if name in values else match.group(0)
    return SHELL_VAR.sub(replace, text)


def lookup(expression, context):
    value = context
    for field_name in expression.split("."):
        if not isinstance(value, dict) or field_name not in value:
            return None
        value = value[field_name]
    return value


def expand(text, context):
    def replace(match):
        expression = match.group(1).strip()
        value = lookup(expression, context)
        if value is None or isinstance(value, (dict, list)):
            return match.group(0)
        return scalar(value)
    return EXPRESSION.sub(replace, scalar(text))


def env_at(parent, values, context):
    result = dict(parent)
    for key, value in mapping(values).items():
        result[str(key)] = expand(value, {**context, "env": result})
    return result


def condition(value, context):
    """Return True/False for simple statically decidable expressions."""
    if isinstance(value, bool):
        return value
    if value is None:
        return True
    text = scalar(value).strip()
    text = re.sub(r"^\$\{\{\s*(.*?)\s*\}\}$", r"\1", text)
    for sep, op in (("||", any), ("&&", all)):
        if sep in text and not any(ch in text for ch in "()"):
            values = [condition(part, context) for part in text.split(sep)]
            if sep == "||" and True in values:
                return True
            if sep == "&&" and False in values:
                return False
            return None if None in values else op(values)
    if text.lower() in {"true", "false"}:
        return text.lower() == "true"
    if text.startswith("!"):
        answer = condition(text[1:].strip(), context)
        return None if answer is None else not answer
    call = re.fullmatch(r"(startsWith|endsWith|contains)\(\s*([\w.]+)\s*,\s*'([^']*)'\s*\)", text)
    if call:
        operation, field, argument = call.groups()
        value = lookup(field, context)
        if not isinstance(value, str):
            return None
        if operation == "contains":
            return argument.casefold() in value.casefold()
        predicate = str.startswith if operation == "startsWith" else str.endswith
        return predicate(value.casefold(), argument.casefold())
    comparison = re.fullmatch(r"\s*([\w.]+)\s*(==|!=)\s*(.+?)\s*", text)
    if comparison:
        left, op, right = comparison.groups()
        left_value = lookup(left, context)
        if right.startswith(("'", '"')) and right.endswith(right[0]):
            right_value = right[1:-1]
        elif right in {"true", "false"} or right.isdigit():
            right_value = right
        else:
            right_value = lookup(right, context)
        if left_value is None or right_value is None:
            return None
        same = scalar(left_value).lower() == scalar(right_value).lower()
        return same if op == "==" else not same
    resolved = lookup(text, context)
    return None if resolved is None else bool(resolved)


def matrices(strategy):
    definition = mapping(strategy).get("matrix", {})
    if not isinstance(definition, dict):
        return [{}], True
    variables = {str(k): v for k, v in definition.items() if k not in {"include", "exclude"}}
    if any(not isinstance(values, list) for values in variables.values()):
        return [{}], True
    combinations = 1
    for values in variables.values():
        combinations *= len(values)
    if combinations > MAX_MATRIX:
        return [{}], True
    excluded = definition.get("exclude") or []
    added = definition.get("include") or []
    if not isinstance(excluded, list) or not isinstance(added, list):
        return [{}], True
    original = [dict(zip(variables, values)) for values in itertools.product(*variables.values())] if variables else []
    original = [
        base for base in original
        if not any(item and all(base.get(k) == v for k, v in item.items()) for item in map(mapping, excluded))
    ]
    expanded = [base.copy() for base in original]
    extras = []
    for item in map(mapping, added):
        found = False
        for base, row in zip(original, expanded):
            if all(k not in base or base[k] == v for k, v in item.items()):
                row.update(item)
                found = True
        if not found and item:
            extras.append(item)
    if len(expanded) + len(extras) > MAX_MATRIX:
        return [{}], True
    if variables or added:
        return expanded + extras, False
    return [{}], False


RUBY_YAML = r'''
require 'json'
require 'yaml'
rows = JSON.parse(STDIN.read).map do |text|
  begin
    parsed = YAML.safe_load(text, aliases: true)
    # YAML 1.1 parses the GitHub Actions key `on` as true.
    parsed['on'] = parsed.delete(true) if parsed.is_a?(Hash) && parsed.key?(true)
    [parsed, nil]
  rescue StandardError => error
    [nil, error.message[0, 512]]
  end
end
puts JSON.generate(rows)
'''


def parse_yaml(texts):
    if yaml is None:
        try:
            result = subprocess.run(
                ["ruby", "-e", RUBY_YAML], input=json.dumps(texts), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8, check=True,
            )
            return json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            return [(None, f"Safe YAML parser unavailable: {exc}") for text in texts]

    class ActionLoader(yaml.SafeLoader):
        pass

    ActionLoader.yaml_implicit_resolvers = copy.deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
    for letter, rules in ActionLoader.yaml_implicit_resolvers.items():
        ActionLoader.yaml_implicit_resolvers[letter] = [
            rule for rule in rules if rule[0] not in {"tag:yaml.org,2002:bool", "tag:yaml.org,2002:timestamp"}
        ]
    ActionLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$", re.I), list("tTfF"),
    )
    results = []
    for text in texts:
        try:
            results.append((yaml.load(text, Loader=ActionLoader), None))
        except (yaml.YAMLError, ValueError, RecursionError) as exc:
            results.append((None, str(exc)[:512]))
    return results


def cmake_sanitizer_options(text):
    """Find literal sanitizer flags guarded by simple CMake option names."""
    options = {}
    active = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0]
        directive = re.match(r"\s*(if|elseif|else|endif)\s*\((.*?)\)\s*$", line, re.I)
        if directive:
            operator, test = directive.groups()
            operator = operator.lower()
            variable = test.strip()
            name = variable.upper() if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", variable) else None
            if operator == "if":
                active.append(name)
            elif active and operator in {"elseif", "else"}:
                active[-1] = name if operator == "elseif" else None
            elif active and operator == "endif":
                active.pop()
        for match in SAN_FLAG.finditer(line):
            enabled = set(match.group(1).lower().split(","))
            for option in active:
                if option and SAN_WORD.search(option.replace("_", " ")):
                    options.setdefault(option, set()).update(enabled)
    return options


def split_shell(line):
    try:
        tokens = shlex.shlex(line, posix=True, punctuation_chars=";&|")
        tokens.whitespace_split = True
        components = [[]]
        for token in tokens:
            if token and set(token) <= set(";&|"):
                if components[-1]:
                    components.append([])
            else:
                components[-1].append(token)
        return [tokens for tokens in components if tokens]
    except ValueError:
        return []


def shell_condition(text):
    text = re.sub(r"^\s*(?:if|elif)\s+|\s*;?\s*then\s*$", "", text.strip())
    tokens = split_shell(text)
    if len(tokens) != 1:
        return None
    words = tokens[0]
    if words and words[0] in {"[", "[[", "test"}:
        words = words[1:]
    if words and words[-1] in {"]", "]]"}:
        words = words[:-1]
    if any("$" in part or "`" in part for part in words):
        return None
    if len(words) == 3 and words[1] in {"==", "=", "!="}:
        return (words[0] == words[2]) == (words[1] != "!=")
    if len(words) == 2 and words[0] in {"-n", "-z"}:
        return bool(words[1]) == (words[0] == "-n")
    return None


def joined_path(*parts):
    combined = posixpath.normpath(posixpath.join(*parts))
    if combined == WORKSPACE:
        return "."
    return combined.removeprefix(WORKSPACE + "/")


def valued_option(arguments, name):
    for i, token in enumerate(arguments):
        if token == name and i + 1 < len(arguments):
            return arguments[i + 1]
        if token.startswith(name + "=") or (len(name) == 2 and token.startswith(name) and len(token) > 2):
            return token[len(name):].lstrip("=")
    return None


def truth(value):
    return scalar(value).lower() in {"true", "on", "yes", "1", "y"}


@dataclass
class Event:
    operation: str
    directory: str | None
    modes: set[str]
    evidence: dict
    unresolved: bool = False


@dataclass
class Assessment:
    configured: dict = field(default_factory=lambda: {name: [] for name in SANITIZERS})
    unresolved: dict = field(default_factory=lambda: {name: [] for name in SANITIZERS})
    build_test: list = field(default_factory=list)
    configurations: list = field(default_factory=list)
    opaque: list = field(default_factory=list)
    ignored_fuzz: list = field(default_factory=list)


class Inspector:
    def __init__(self, root):
        self.root = root.resolve()
        self.yaml_cache = {}
        self.assessment = Assessment()
        self.cmake_cache = {}

    def read(self, path):
        path = (self.root / path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            return None
        try:
            if path.stat().st_size <= MAX_FILE:
                return path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            pass
        return None

    def yaml_files(self, paths):
        pending = [(path, self.read(path)) for path in paths if path not in self.yaml_cache]
        readable = [(path, text) for path, text in pending if text is not None]
        for (path, _), result in zip(readable, parse_yaml([s for _, s in readable])):
            self.yaml_cache[path] = result
        for path, text in pending:
            if text is None:
                self.yaml_cache[path] = (None, "Unreadable or oversized workflow/action file")
        return {path: self.yaml_cache[path] for path in paths}

    def cmake_options(self, source):
        if source in self.cmake_cache:
            return self.cmake_cache[source]
        files = [joined_path(source, "CMakeLists.txt")]
        for directory in (joined_path(source, "cmake"),):
            root = (self.root / directory).resolve()
            if root.is_relative_to(self.root) and root.is_dir():
                files.extend(str(path.relative_to(self.root)) for path in sorted(root.glob("*.cmake"))[:40])
        result = {}
        for filename in files:
            for key, values in cmake_sanitizer_options(self.read(filename) or "").items():
                result.setdefault(key, set()).update(values)
        self.cmake_cache[source] = result
        return result

    def flags(self, tokens, values, source=None):
        compiler_vars = ("CFLAGS", "CPPFLAGS", "CXXFLAGS", "LDFLAGS", "CC", "CXX", "CLANG_FLAGS")
        material = " ".join([*(values.get(k, "") for k in compiler_vars), *tokens])
        enabled = set()
        for match in re.finditer(r"(?<![A-Za-z0-9_-])(-f(?:no-)?sanitize)=([A-Za-z0-9_,\-]+)", material, re.I):
            name, values_list = match.groups()
            targets = set(values_list.lower().split(","))
            if name.lower().startswith("-fno-"):
                enabled.difference_update(enabled if "all" in targets else targets)
            else:
                enabled.update(targets)
        unresolved = False
        if source is not None:
            options = self.cmake_options(source)
            for token in tokens:
                definition = CMAKE_OPTION.fullmatch(token)
                if definition:
                    option, value = definition.groups()
                    native = options.get(option.upper(), set())
                    if truth(value):
                        enabled.update(native)
                        if not native and SAN_WORD.search(option.replace("_", " ")):
                            unresolved = True
                    elif SAN_WORD.search(option.replace("_", " ")) and "$" in value:
                        unresolved = True
        if "$" in material and (SAN_WORD.search(material) or "sanitize=" in material):
            unresolved = True
        return {name for name, flag in SANITIZERS.items() if flag in enabled}, unresolved

    def evidence(self, basis, path, line=None, command=None, **extra):
        evidence = {**basis, "file": path, **extra}
        if line is not None:
            evidence["line"] = line
        if command is not None:
            evidence["command"] = command[:800]
        return evidence

    def unknown(self, evidence, modes=None):
        self.assessment.opaque.append(evidence)
        for mode in modes or SANITIZERS:
            self.assessment.unresolved[mode].append(evidence)

    def event(self, words, values, cwd, basis, path, line, uncertain=False):
        command = posixpath.basename(words[0]).strip("()")
        args = words[1:]
        proof = self.evidence(basis, path, line, shlex.join(words))
        operation = None
        output = cwd
        source = None
        if command == "cmake":
            if "--build" in args or any(token.startswith("--build=") for token in args):
                target = valued_option(args, "--build")
                output = joined_path(cwd, target) if target and not target.startswith("-") else None
                operation = "build-test" if valued_option(args, "--target") in {"test", "check"} else "build"
            elif "--workflow" in args or any("--preset" in token for token in args):
                self.unknown({**proof, "reason": "CMake preset or workflow needs resolution"})
            elif args and (valued_option(args, "-S") or not args[0].startswith(("-E", "-P", "--", "-L"))):
                operation = "configure"
                target = valued_option(args, "-B")
                output = joined_path(cwd, target) if target else cwd
                src = valued_option(args, "-S")
                if src is None and not args[0].startswith("-"):
                    src = args[0]
                source = joined_path(cwd, src or ".")
        elif command in {"make", "gmake", "ninja", "gnumake"}:
            target = valued_option(args, "-C")
            output = joined_path(cwd, target) if target else cwd
            operation = "build-test" if any(TEST_TARGET.fullmatch(a) for a in args) else "build"
        elif command == "ctest":
            if not any(a in {"-N", "--help", "--version"} or a.startswith("--show-only") for a in args):
                if "--build-and-test" in args and len(args) >= args.index("--build-and-test") + 3:
                    index = args.index("--build-and-test")
                    source = joined_path(cwd, args[index + 1])
                    output = joined_path(cwd, args[index + 2])
                    operation = "build-test" if "--test-command" in args else "build"
                else:
                    target = valued_option(args, "--test-dir")
                    output = joined_path(cwd, target) if target else cwd
                    operation = "test"
        elif command == "meson" and args:
            if args[0] in {"setup", "compile", "test"}:
                operation = {"setup": "configure", "compile": "build", "test": "test"}[args[0]]
                target = valued_option(args, "-C") or (args[1] if args[0] == "setup" and len(args) > 1 else None)
                output = joined_path(cwd, target) if target else cwd
        elif command in {"clang", "clang++", "gcc", "g++", "cc", "c++"} or re.fullmatch(r"(?:clang|gcc|g\+\+|clang\+\+)-\d+", command):
            if args and not all(a in {"-v", "--version", "-dumpversion"} for a in args):
                operation = "build"
                target = valued_option(args, "-o")
                output = joined_path(cwd, posixpath.dirname(target)) if target else cwd
        elif command in {"pytest", "run-tests", "run_tests"} or TEST_TARGET.fullmatch(command):
            if not args or args[0] not in {"=", "==", "!=", "-d", "-f", "-n", "-z"}:
                operation = "test"
        elif command == "configure":
            operation = "configure"
        if operation is None:
            return None
        proof["working_directory"] = cwd
        if source is not None:
            proof["source_directory"] = source
        if output is not None:
            proof["build_directory"] = output
        modes, unresolved = self.flags(args, values, source)
        return Event(operation, output, modes, proof, uncertain or unresolved or bool(output and "$" in output))

    def trace_shell(self, script, cwd, environment, context, basis, path, inherited_risk=False, stack=()):
        events = []
        conditions = []
        values = dict(environment)
        shared = {}
        # Each conditional tracks whether a prior branch ran, the current branch,
        # and whether the expression could be evaluated from the matrix values.
        for line_number, line in enumerate(script.replace("\\\n", " ").splitlines(), 1):
            line = match_env(expand(line.strip(), {**context, "env": values}), values)
            if not line or line.startswith("#"):
                continue
            if re.match(r"^if\s+", line):
                result = shell_condition(line)
                conditions.append([result, result])
                continue
            if re.match(r"^elif\s+", line) and conditions:
                prior, _ = conditions[-1]
                result = False if prior is True else shell_condition(line)
                conditions[-1] = [True if prior is True or result is True else None if prior is None or result is None else False,
                                  result if prior is not None else None]
                continue
            if re.match(r"^else(?:\s|$)", line) and conditions:
                prior, _ = conditions[-1]
                conditions[-1] = [True, None if prior is None else not prior]
                continue
            if re.match(r"^fi\b", line) and conditions:
                conditions.pop()
                continue
            if any(current is False for _, current in conditions):
                continue
            unclear = inherited_risk or any(current is None for _, current in conditions)
            if unclear and not inherited_risk and SAN_WORD.search(line):
                self.unknown(self.evidence(basis, path, line_number, line, reason="Unresolved shell control flow"))
            if "GITHUB_ENV" in line and not unclear:
                match = re.search(r"(?:echo|printf)\s+['\"]?([A-Za-z_][A-Za-z_0-9]*)=([^\n]*?)['\"]?\s*>>", line)
                if match:
                    key, value = match.groups()
                    shared[key] = value.strip().strip("'\"")
                continue
            for words in split_shell(line):
                words = [word for word in words if word]
                if not words:
                    continue
                is_export = words[0] in {"export", "local", "readonly"}
                if is_export or words[0] == "env":
                    words.pop(0)
                assignment = {}
                while words and (match := ASSIGNMENT.fullmatch(words[0])):
                    assignment[match[1]] = match[2]
                    words.pop(0)
                if not words:
                    if not unclear:
                        values.update(assignment)
                    continue
                if words[0] in {"sudo", "time", "command", "exec"}:
                    words = words[1:]
                if not words:
                    continue
                if words[0] in {"test", "[", "[[", "echo", "printf", "true", "false"}:
                    continue
                if words[0] == "cd" and len(words) > 1:
                    if not unclear:
                        cwd = joined_path(cwd, words[1])
                    continue
                event = self.event(words, {**values, **assignment}, cwd, basis, path, line_number, unclear)
                if event is not None:
                    events.append(event)
                    continue
                target, parameters = words[0], words[1:]
                if posixpath.basename(target) in {"sh", "bash", "dash", "zsh"}:
                    if parameters and not parameters[0].startswith("-"):
                        target, parameters = parameters[0], parameters[1:]
                if not any(ch in target for ch in "$*?`") and (target.startswith("./") or target.endswith(".sh")):
                    filename = joined_path(cwd, target)
                    contents = self.read(filename)
                    if contents is not None and filename not in stack and len(stack) < 4:
                        nested_env = {**values, **assignment, **{str(i + 1): token for i, token in enumerate(parameters)}}
                        nested_env["0"] = target
                        contents = contents.replace('"$@"', shlex.join(parameters)).replace("$@", shlex.join(parameters))
                        nested, _ = self.trace_shell(contents, cwd, nested_env, context, basis, filename, unclear, (*stack, filename))
                        if nested:
                            events.extend(nested)
                            continue
                if OPAQUE_CHECK.search(target.replace("_", " ").replace("-", " ")) or SAN_WORD.search(" ".join(words)):
                    proof = self.evidence(basis, path, line_number, shlex.join(words), reason="Build/test script or command could not be resolved")
                    self.unknown(proof)
        return events, shared

    def trace_steps(self, steps, cwd, env, context, basis, path, inherited_risk=False, stack=()):
        events = []
        for number, item in enumerate(steps if isinstance(steps, list) else [], 1):
            item = mapping(item)
            current = env_at(env, item.get("env"), context)
            ctx = {**context, "env": current}
            guard = condition(item.get("if"), ctx)
            if guard is False:
                continue
            step_basis = {
                **basis, "step": item.get("name") or item.get("id") or number,
                "step_condition": item.get("if"),
                "conditional": basis.get("conditional", False) or item.get("if") is not None,
                "nonblocking": basis.get("nonblocking", False) or condition(item.get("continue-on-error", False), ctx) is True,
            }
            variant_risk = inherited_risk or (guard is None and bool(re.search(r"\bmatrix\.", scalar(item.get("if")))))
            work = joined_path(expand(item.get("working-directory", cwd), ctx))
            if item.get("run") is not None:
                nested, shared = self.trace_shell(scalar(item["run"]), work, current, ctx, step_basis, path, variant_risk, stack)
                events.extend(nested)
                env.update(shared)
                continue
            uses = expand(item.get("uses", ""), ctx)
            if not uses:
                continue
            if uses.startswith("./") and uses not in stack and len(stack) < 4:
                files = [joined_path(uses, ext) for ext in ("action.yml", "action.yaml")]
                parsed = self.yaml_files(files)
                action = next((mapping(value) for value, error in parsed.values() if value and not error), {})
                action_inputs = {str(k): mapping(v).get("default", "") for k, v in mapping(action.get("inputs")).items()}
                action_inputs.update({str(k): expand(v, ctx) for k, v in mapping(item.get("with")).items()})
                runs = mapping(action.get("runs"))
                if runs.get("using") == "composite":
                    event_path = next((name for name, (value, error) in parsed.items() if value and not error), path)
                    nested_ctx = {**ctx, "inputs": action_inputs, "github": {"action_path": uses.removeprefix("./")}}
                    events.extend(self.trace_steps(runs.get("steps"), cwd, current, nested_ctx, step_basis, event_path, variant_risk, (*stack, uses)))
                    continue
            if uses.startswith("./") or OPAQUE_CHECK.search(uses.split("@", 1)[0].replace("-", " ")):
                self.unknown(self.evidence(step_basis, path, command=uses, reason="Opaque build/test action"))
        return events

    def classify(self, events):
        configured = {}
        built = []
        for event in events:
            op, directory, modes, evidence, unresolved = event.operation, event.directory, event.modes, event.evidence, event.unresolved
            if op == "configure":
                configured[directory] = event
                if not unresolved:
                    self.assessment.configurations.append({**evidence, "operation": op})
                if unresolved and modes:
                    self.unknown({**evidence, "reason": "Instrumentation setup is conditional or unresolved"}, modes)
                continue
            if not unresolved:
                self.assessment.build_test.append({**evidence, "operation": op})
            elif op in {"build", "test", "build-test"}:
                self.unknown({**evidence, "reason": "CI command is conditional on an unresolved expression"}, modes)
            if op.startswith("build"):
                recipe = configured.get(directory)
                instrumented = modes | (recipe.modes if recipe else set())
                sources = [recipe.evidence, evidence] if recipe else [evidence]
                risky = unresolved or bool(recipe and recipe.unresolved)
                built.append((event, instrumented, risky, sources))
            if op in {"test", "build-test"}:
                for build_event, modes_built, risky, sources in built:
                    if not modes_built:
                        continue
                    same_dir = build_event.directory == directory
                    credible_path = same_dir or build_event.directory is None or directory is None
                    if not (risky or unresolved) and credible_path:
                        for mode in modes_built:
                            self.assessment.configured[mode].append({
                                **evidence, "build": sources, "test": evidence,
                                "reason": "Instrumented build and test command in one job variant",
                            })
                    else:
                        self.unknown({**evidence, "build": sources, "reason": "Instrumented build and test path could not be matched"}, modes_built)
        for event, modes, risky, sources in built:
            for mode in modes:
                if not any(hit.get("build") == sources for hit in self.assessment.configured[mode]):
                    self.assessment.unresolved[mode].append({**event.evidence, "build": sources, "reason": "Instrumentation lacks a resolved test path"})

    def workflow(self, filename, workflow, supplied=None, inherited=None, stack=()):
        workflow = mapping(workflow)
        trigger = workflow.get("on", workflow.get(True, workflow.get("true")))
        if isinstance(trigger, str):
            triggers = [trigger]
        elif isinstance(trigger, dict):
            triggers = list(trigger)
        elif isinstance(trigger, list):
            triggers = trigger
        else:
            triggers = []
        if not triggers or (triggers == ["workflow_call"] and supplied is None):
            return
        inputs = {str(k): mapping(v).get("default", "") for k, v in mapping(mapping(mapping(trigger).get("workflow_call")).get("inputs")).items()}
        inputs.update(supplied or {})
        base_context = {"inputs": inputs, "github": {"workspace": WORKSPACE}, "runner": {"workspace": WORKSPACE + "/.."}}
        basis = {
            "workflow": inherited.get("workflow", filename) if inherited else filename,
            "trigger": inherited.get("trigger", triggers) if inherited else triggers,
            "nonblocking": inherited.get("nonblocking", False) if inherited else False,
            "conditional": inherited.get("conditional", False) if inherited else bool(triggers and set(triggers) <= {"schedule", "workflow_dispatch", "workflow_call", "workflow_run"}),
        }
        if not isinstance(workflow.get("jobs"), dict):
            self.unknown(self.evidence(basis, filename, reason="Workflow has no readable jobs mapping"))
            return
        workflow_env = env_at({"GITHUB_WORKSPACE": WORKSPACE}, workflow.get("env"), base_context)
        for job_name, job in workflow["jobs"].items():
            job = mapping(job)
            variants, dynamic = matrices(job.get("strategy"))
            for matrix in variants:
                context = {**base_context, "matrix": matrix}
                current = env_at(workflow_env, job.get("env"), context)
                context["env"] = current
                guard = condition(job.get("if"), context)
                if guard is False:
                    continue
                current_basis = {
                    **basis, "job": job_name, "matrix": matrix,
                    "runner": expand(job.get("runs-on", ""), context),
                    "job_condition": job.get("if"),
                    "conditional": basis["conditional"] or job.get("if") is not None,
                    "nonblocking": basis["nonblocking"] or condition(job.get("continue-on-error", False), context) is True,
                }
                job_label = f"{job_name} {job.get('name', '')}"
                signals = f"{posixpath.basename(filename)} {workflow.get('name', '')} {job_label}"
                if FUZZ.search(signals):
                    self.assessment.ignored_fuzz.append(self.evidence(current_basis, filename, reason="Fuzz-labelled workflow or job"))
                    continue
                if dynamic:
                    self.unknown(self.evidence(current_basis, filename, reason="Dynamic or oversized matrix"))
                if job.get("uses") is not None:
                    uses = expand(job["uses"], context)
                    if uses.startswith(("./.github/workflows/", "$/.github/workflows/")):
                        path = uses[2:]
                        if path not in stack and len(stack) < 4:
                            called, error = self.yaml_files([path])[path]
                            if not error and called:
                                call_args = {str(k): expand(v, context) for k, v in mapping(job.get("with")).items()}
                                self.workflow(path, called, call_args, current_basis, (*stack, path))
                                continue
                    self.unknown(self.evidence(current_basis, filename, command=uses, reason="Opaque reusable workflow"))
                    continue
                defaults = mapping(mapping(workflow.get("defaults")).get("run"))
                overrides = mapping(mapping(job.get("defaults")).get("run"))
                cwd = expand({**defaults, **overrides}.get("working-directory", "."), context)
                uncertain = dynamic or guard is None and bool(re.search(r"\bmatrix\.", scalar(job.get("if"))))
                events = self.trace_steps(job.get("steps"), cwd, current, context, current_basis, filename, uncertain)
                self.classify(events)


def unique(records, limit=12):
    seen = set()
    result = []
    for record in records:
        key = json.dumps(record, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            result.append(record)
            if len(result) == limit:
                break
    return result


def inspect_ci(checkout: Path) -> dict:
    inspector = Inspector(Path(checkout))
    directory = inspector.root / ".github" / "workflows"
    files = [str(path.relative_to(inspector.root)) for path in sorted(directory.iterdir())
             if path.suffix.lower() in {".yaml", ".yml"}] if directory.is_dir() else []
    for filename, (workflow, error) in inspector.yaml_files(files).items():
        if error:
            inspector.unknown({"file": filename, "reason": error})
        else:
            inspector.workflow(filename, workflow, stack=(filename,))
    assessment = inspector.assessment
    build = unique(assessment.build_test)
    opaque = unique(assessment.opaque)
    linux = re.compile(r"\b(?:ubuntu|linux|debian|fedora|alpine|rocky|centos)\b", re.I)
    candidate_operations = [*assessment.configurations, *assessment.build_test]
    linux_operations = unique([hit for hit in candidate_operations if linux.search(hit.get("runner", ""))], 48)
    result = {"linux_operations": linux_operations, "build_test_ci": {
        "status": "yes" if build else "uncertain" if opaque else "no",
        "evidence": build or opaque,
    }}
    for sanitizer in SANITIZERS:
        configured = unique(assessment.configured[sanitizer])
        uncertain = unique(assessment.unresolved[sanitizer])
        result[sanitizer] = {
            "status": "configured" if configured else "uncertain" if uncertain else "absent",
            "evidence": configured or uncertain,
            "conditionally_configured": bool(configured) and all(x.get("conditional") for x in configured),
            "nonblocking_configured": bool(configured) and all(x.get("nonblocking") for x in configured),
        }
    result.update({"workflow_files": files, "ignored_fuzz_jobs": unique(assessment.ignored_fuzz)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    if not args.checkout.is_dir():
        parser.error("checkout must be a directory at the pinned commit")
    print(json.dumps(inspect_ci(args.checkout), indent=2, default=str))


if __name__ == "__main__":
    main()
