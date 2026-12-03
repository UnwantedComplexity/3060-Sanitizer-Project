#!/usr/bin/env python3
"""Reassess the frozen draw against pinned, project-owned Linux test suites."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess

from inspect_ci import inspect_ci
from sample import (
    INDEPENDENT_PROJECT, LINUX, TARGET, TEST_DECLARATION, TEST_OPTION_NAME,
    TEST_OPTIONS, checkout_candidate, documentation_ci, evidence, first_party,
    git, parallel_candidates, text_file, write_frozen_sample, write_json,
)


STUDY = Path(__file__).resolve().parents[1]
DEPENDENCY_DIRS = {'compat', 'ext', 'external', 'libraries', 'thirdpartycode', 'packages', 'middlewares', 'middleware', 'prebuilt', 'roms'}
DEPENDENCY_NAMES = {'googletest', 'catch2', 'kissfft', 'zlib', 'zlibng', 'libz', 'libpng', 'utf8proc', 'fftw3', 'asmjit', 'opus', 'protobufc', 'jansson', 'wfa2lib', 'libmetal', 'milagrocryptoc', 'llamacpp', 'lvgl', 'libssh2', 'mbedtls', 'nlohmannjson', 'libjpegturbo', 'libdeflate', 'hiredis'}
CMAKE_REFERENCE = re.compile(r'^\s*(add_subdirectory|include)\s*\(\s*["\']?([^\s)"\']+)', re.I | re.M)
NO_OP_TEST = re.compile(r'(?i)^\s*add_test\s*\(\s*(?:name\s+)?(?:no[_-]?tests?|dummy[_-]?test)\b|\bcommand\s+(?:true|\$\{CMAKE_COMMAND\}\s+-E\s+true)\s*\)')
NON_PROJECT_STEP = re.compile(r'\b(?:install|build|download)\b.*\b(?:dependencies|dependency|toolchain)\b|\b(?:lint|codeql|release|deploy|docs?|documentation|package-check)\b', re.I)


def canonical_name(text):
    return re.sub(r'[^a-z0-9]+', '', text.casefold())


def owned_file(name, repository):
    if not first_party(name):
        return False
    for part in PurePosixPath(name).parts[:-1]:
        normalized = canonical_name(re.sub(r'[-_]v?\d+(?:\.\d+)+.*$', '', part))
        if part.casefold() in DEPENDENCY_DIRS:
            return False
        if normalized in DEPENDENCY_NAMES and normalized != canonical_name(repository.split('/')[-1]):
            return False
    return True


def registrations(name, content):
    for match in TEST_DECLARATION.finditer(content):
        start = match.start()
        while start < len(content) and content[start].isspace():
            start += 1
        single_line = content[start:].split('\n', 1)[0]
        body = content[start:content.find(')', match.end()) + 1]
        if body and NO_OP_TEST.search(body):
            continue
        yield evidence(name, single_line, line=content.count('\n', 0, start) + 1)


def test_graph(entry, files):
    root = posixpath.dirname(entry) or '.'
    pending = [(entry, root)]
    seen = set()
    while pending:
        name, source = pending.pop()
        if name in seen or name not in files:
            continue
        seen.add(name)
        yield name
        file_directory = posixpath.dirname(name) or '.'
        for command, argument in CMAKE_REFERENCE.findall(files[name]):
            for variable, value in {
                'CMAKE_CURRENT_SOURCE_DIR': source, 'CMAKE_CURRENT_LIST_DIR': file_directory,
                'CMAKE_SOURCE_DIR': root, 'PROJECT_SOURCE_DIR': root,
            }.items():
                if argument.startswith('${' + variable + '}/'):
                    argument = posixpath.relpath(value, source) + argument[len(variable) + 3:]
            if '$' in argument or argument.startswith('/'):
                continue
            if command.lower() == 'add_subdirectory':
                child = posixpath.normpath(posixpath.join(source, argument))
                pending.append((posixpath.join(child, 'CMakeLists.txt'), child))
            else:
                module = argument if argument.endswith('.cmake') else argument + '.cmake'
                for containing in (source, file_directory, posixpath.join(root, 'cmake')):
                    pending.append((posixpath.normpath(posixpath.join(containing, module)), source))


def linux_proof(checkout, tracked, ci):
    events = [event for event in ci['linux_operations']
              if not NON_PROJECT_STEP.search(' '.join(str(event.get(field, '')) for field in ('step', 'job', 'workflow')))]
    build_test = [event for event in events if event['operation'] != 'configure']
    documents = []
    for filename in tracked:
        if '/' in filename or not re.match(r'(?i)^(?:README|INSTALL|BUILD)', filename):
            continue
        content = text_file(checkout, filename)
        for index, line in enumerate(content.splitlines(), 1):
            if LINUX.search(line) and re.search(r'(?i)cmake|build|compil|support|install|apt[- ]|dependencies', line):
                documents.append(evidence(filename, line, line=index))
    return events, build_test, documents[:8]


def roots(checkout, tracked, row, linux_events):
    files = {filename: text_file(checkout, filename) for filename in tracked
             if (filename.rsplit('/', 1)[-1] == 'CMakeLists.txt' or filename.endswith('.cmake'))
             and owned_file(filename, row['repository'])}
    files = {name: content for name, content in files.items() if content}
    tests = {name: list(registrations(name, content)) for name, content in files.items()}
    tests = {name: proofs for name, proofs in tests.items() if proofs}
    roots = []
    for name in files:
        if name.rsplit('/', 1)[-1] != 'CMakeLists.txt':
            continue
        directory = posixpath.dirname(name) or '.'
        if directory != '.' and not INDEPENDENT_PROJECT.search(files[name]):
            continue
        graph = sorted(test_graph(name, files))
        proof = [hit for filename in graph for hit in tests.get(filename, ())]
        if not proof:
            continue
        links = [event for event in linux_events if event.get('source_directory') == directory
                 or directory != '.' and event.get('working_directory') == directory]
        basename = canonical_name(row['repository'].split('/')[-1])
        product = any(canonical_name(part) in {basename, basename.removeprefix('lib')}
                      for part in PurePosixPath(directory).parts)
        options = set()
        for filename in graph:
            for option in TEST_OPTIONS.findall(files[filename]):
                if TEST_OPTION_NAME.search(option) and not re.search(r'FUZZ|BENCH|PERF|INTEGRATION', option, re.I):
                    options.add(f'-D{option}=ON')
        roots.append({'directory': directory, 'owned_name': product, 'evidence': [evidence(name, f'CMake entry {name}'), *proof[:8]],
                      'options': sorted(options), 'linux_links': links[:6]})
    roots.sort(key=lambda candidate: (not candidate['linux_links'], candidate['directory'] != '.',
                                     not candidate['owned_name'], len(PurePosixPath(candidate['directory']).parts), candidate['directory']))
    return roots, len(tests)


def assess(row, checkouts, output, overrides):
    manifest = {field: row[field] for field in ('rank', 'key', 'repository', 'commit', 'url')}
    manifest.update(source_dir='.', cmake_args=[])
    checkout = checkouts / row['key']
    review = overrides.get(row['key'])
    pinned = False
    if not checkout.is_dir():
        retrieval = output / 'retrieval' / (row['key'] + '.json')
        detail = [json.loads(retrieval.read_text())] if retrieval.is_file() else []
        eligibility = {'status': 'unavailable', 'reason': 'Pinned revision unavailable for source inspection.', 'evidence': detail}
    else:
        try:
            if git(checkout, 'rev-parse', 'HEAD', timeout=15).strip() != row['commit']:
                raise ValueError('Checkout HEAD does not match the frozen commit.')
            pinned = True
            tracked = git(checkout, 'ls-files', '-z', timeout=45).rstrip('\0').split('\0')
            ci = inspect_ci(checkout)
            manifest['ci'] = ci
            linux_events, linux_build, docs = linux_proof(checkout, tracked, ci)
            choices, declaration_files = roots(checkout, tracked, row, linux_events)
            manifest['qualification_scan'] = {'roots': choices[:8], 'declaration_files': declaration_files,
                                               'linux_activity': linux_build[:6], 'linux_docs': docs}
            ci_status = ci['build_test_ci']['status']
            chosen = choices[0] if choices else None
            if chosen:
                manifest.update(source_dir=chosen['directory'], cmake_args=chosen['options'])
            direct = chosen and any(event['operation'] != 'configure' or
                                    any(build['job'] == event['job'] and build['workflow'] == event['workflow']
                                        and build.get('build_directory') == event.get('build_directory') for build in linux_build)
                                    for event in chosen['linux_links'])
            docs_and_job = chosen and docs and ci_status == 'yes' and (chosen['directory'] == '.' or chosen['owned_name'])
            native_job = chosen and linux_build and (chosen['directory'] == '.' or chosen['owned_name'])
            if ci_status == 'no' or documentation_ci(checkout, ci['build_test_ci']['evidence']):
                status, reason = 'excluded', 'Pinned GitHub Actions files show no project build or test job.'
            elif not choices and not declaration_files:
                status, reason = 'uncertain', 'Static scan found no first-party test registration. Check wrappers or generated CMake.'
            elif not chosen:
                status, reason = 'uncertain', 'Test registrations do not connect to a statically resolved CMake build root.'
            elif direct or docs_and_job or native_job:
                status = 'eligible'
                reason = 'Pinned first-party registration is linked to a CMake root with supporting project build/test and Linux evidence.'
            else:
                status, reason = 'uncertain', 'Found a CMake test graph, but the pinned CI and Linux evidence do not identify the same project.'
            proof = chosen['evidence'] if chosen else []
            if chosen:
                proof = [*proof, *chosen['linux_links']]
            eligibility = {'status': status, 'reason': reason, 'evidence': [*proof, *linux_build[:6], *docs[:3]]}
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            eligibility = {'status': 'unavailable', 'reason': str(error)[-500:], 'evidence': []}
    if review:
        if review['commit'] != row['commit']:
            raise ValueError(f"Review pin mismatch for {row['key']}")
        if review['status'] == 'eligible' and not pinned:
            raise ValueError(f"Eligible override requires pinned source for {row['key']}")
        eligibility.update(reviewed_source=review['review_file'], **{name: review[name] for name in ('status', 'reason', 'evidence')})
        for field in ('source_dir', 'cmake_args'):
            if field in review:
                manifest[field] = review[field]
        if review['status'] == 'eligible' and not (checkout / manifest['source_dir'] / 'CMakeLists.txt').is_file():
            raise ValueError(f"Eligible override requires a CMake source root for {row['key']}")
    manifest['eligibility'] = eligibility
    return manifest


def review_inputs(output):
    decisions = {}
    for path in sorted(output.glob('eligibility-*.json')):
        for key, review in json.loads(path.read_text()).items():
            if key in decisions:
                raise ValueError(f"Duplicate eligibility decision for {key} in {path.name}")
            decisions[key] = {**review, 'review_file': path.name}
    return decisions


def retry_source(checkouts, row, output):
    try:
        checkout_candidate(checkouts.parent, row)
        result = {'status': 'fetched', 'commit': row['commit']}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = error.stderr if isinstance(error, subprocess.CalledProcessError) else str(error)
        result = {'status': 'unavailable', 'reason': str(detail)[-1000:]}
    write_json(output / 'retrieval' / (row['key'] + '.json'), result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--draw', type=Path, default=STUDY / 'inputs' / 'queue.jsonl')
    parser.add_argument('--checkouts', type=Path, default=STUDY / '.cache' / 'checkouts')
    parser.add_argument('--output', type=Path, default=STUDY / 'inputs')
    parser.add_argument('--through', type=int, default=420)
    parser.add_argument('--workers', type=int, default=10)
    parser.add_argument('--retry-missing', action='store_true', help='retry missing source for reviewed ranks before qualification')
    args = parser.parse_args()
    output = args.output.resolve()
    (output / 'manifests').mkdir(parents=True, exist_ok=True)
    draw = args.draw.read_bytes()
    metadata = json.loads(args.draw.with_name('sampling.json').read_text())
    if hashlib.sha256(draw).hexdigest() != metadata['queue_sha256']:
        parser.error('Frozen draw checksum mismatch')
    rows = [json.loads(line) for line in draw.splitlines()]
    overrides = review_inputs(output)
    if args.retry_missing:
        if args.checkouts.name != 'checkouts':
            parser.error('--retry-missing requires a source cache directory named checkouts')
        args.checkouts.mkdir(parents=True, exist_ok=True)
        (output / 'retrieval').mkdir(exist_ok=True)
        missing = [row for row in rows[:args.through] if not (args.checkouts / row['key']).is_dir()
                   and overrides.get(row['key'], {}).get('status') != 'excluded']
        parallel_candidates(args.checkouts, missing, lambda checkouts, row:
                            retry_source(checkouts, row, output), args.workers)
    selected, unresolved = [], []
    counts = Counter()
    scanned = 0
    possible_admissions, earliest_possible_cutoff = 0, None
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = pool.map(lambda row: assess(row, args.checkouts, output, overrides), rows[:args.through])
        for manifest in pending:
            key = manifest['key']
            write_json(output / 'manifests' / (key + '.json'), manifest)
            if len(selected) == TARGET:
                continue
            scanned = manifest['rank']
            status = manifest['eligibility']['status']
            counts[status] += 1
            if status != 'excluded':
                possible_admissions += 1
                if possible_admissions == TARGET:
                    earliest_possible_cutoff = scanned
            if status == 'eligible':
                selected.append(key)
            elif status in {'unavailable', 'uncertain'}:
                unresolved.append(key)
            if scanned <= 10 or scanned % 25 == 0:
                print(f"Rank {scanned}: {dict(counts)}", flush=True)
    cohort = {
        'selected': selected, 'unresolved_before_cutoff': unresolved,
        'target': TARGET, 'complete': len(selected) == TARGET and not unresolved,
        'exhausted': len(rows) == scanned and len(selected) < TARGET,
        'admitted': len(selected), 'cutoff_rank': scanned, 'assessed_through_rank': scanned,
        'decision_counts': dict(counts),
        'earliest_cutoff_if_all_unresolved_qualify': earliest_possible_cutoff,
    }
    if args.draw.resolve().parent != output:
        (output / 'queue.jsonl').write_bytes(draw)
        write_json(output / 'sampling.json', metadata)
    write_frozen_sample(output, rows, cohort)
    write_json(output / 'cohort.json', cohort)
    print(f"Selected {len(selected)} at rank {scanned}; decisions {dict(counts)}", flush=True)


if __name__ == '__main__':
    main()
