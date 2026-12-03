#!/usr/bin/env python3
"""Shared frozen draw, pinned source, and eligibility evidence helpers."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parents[1]
FRAME = HERE.parent / 'population-analysis' / 'cmake-ctest-frame.csv'
SEED = 3060
TARGET = 266
REPOSITORY_NAME = re.compile(r'[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+\Z')
COMMIT = re.compile(r'[0-9a-f]{40}\Z')
MODERN_GIT = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
              '-c', 'submodule.recurse=false', '-c', 'protocol.file.allow=never',
              '-c', 'credential.helper=']
GIT_ENV = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_TERMINAL_PROMPT': '0', 'GIT_LFS_SKIP_SMUDGE': '1'}
TEST_DECLARATION = re.compile(
    r'^\s*(?:add_test|gtest_discover_tests|gtest_add_tests|catch_discover_tests|'
    r'doctest_discover_tests|add_cmocka_test(?:_with_mocks)?)\s*\(', re.I | re.M)
TEST_OPTIONS = re.compile(
    r'^\s*(?:[\w]*option)\s*\(\s*([\w]+)\b', re.I | re.M)
INDEPENDENT_PROJECT = re.compile(r'^\s*(?:project|cmake_minimum_required)\s*\(', re.I | re.M)
TEST_OPTION_NAME = re.compile(
    r'(^BUILD_TESTING$|(?:^|_)(?:BUILD|ENABLE|WITH|INCLUDE|USE)_(?:UNIT_?)?TEST(?:S|ING)?$|\bTESTS?(?:_ENABLED|_ENABLE)$)', re.I)
LINUX = re.compile(r'\b(?:ubuntu|linux|debian|fedora|alpine|rocky|centos)\b', re.I)
DOCLINK = re.compile(r'\b(?:docs?|pdf|documentation|specification|asciidoc)\b', re.I)
SKIP_PARTS = {
    'thirdparty', 'third_party', 'third-party', '3rdparty', '3rd_party', 'external',
    'extern', 'externals', 'vendor', 'vendored', 'vendors', 'deps', 'dependencies',
    'submodules', '.git', 'examples', 'samples', 'fixture', 'fixtures', 'testdata', 'doc', 'docs',
}


def evidence(path, text, *, line=None):
    record = {'file': str(path), 'text': text.strip()[:400]}
    if line is not None:
        record['line'] = line
    return record


def text_file(checkout, path):
    candidate = checkout / path
    try:
        if candidate.is_symlink() or not candidate.resolve().is_relative_to(checkout.resolve()):
            return ''
        if candidate.stat().st_size > 2 * 1024 * 1024:
            return ''
        return candidate.read_text(errors='replace')
    except (OSError, ValueError):
        return ''


def first_party(path):
    return not any(part.casefold() in SKIP_PARTS for part in PurePosixPath(path).parts[:-1])


def documentation_ci(checkout, ci_evidence):
    paths = {record.get('workflow') for record in ci_evidence if isinstance(record, dict)}
    if not paths or None in paths:
        return False
    return all(DOCLINK.search(PurePosixPath(name).stem) and
               re.search(r'(?i)\.(?:pdf|adoc)\b|asciidoctor', text_file(checkout, name))
               for name in paths)


def evidence_summary(manifest, limit=3):
    parts = []
    for record in manifest['eligibility'].get('evidence', [])[:limit]:
        if not isinstance(record, dict):
            continue
        where = record.get('file', '')
        if record.get('line'):
            where += f":{record['line']}"
        text = str(record.get('text') or record.get('command') or '').strip().replace('\n', ' ')
        parts.append(f"{where} {text[:180]}")
    return ' | '.join(parts)


def write_frozen_sample(work, candidates, cohort):
    """Write the frozen sample metadata and the full eligibility ledger."""
    metadata = read_json(work / 'sampling.json')
    cutoff = cohort['cutoff_rank']
    rows = []
    selected_set = set(cohort['selected'])
    for candidate in candidates:
        if candidate['rank'] > cutoff:
            continue
        filename = work / 'manifests' / (candidate['key'] + '.json')
        manifest = read_json(filename)
        eligibility = manifest['eligibility']
        ci = manifest.get('ci', {})
        asan = ci.get('asan', {})
        ubsan = ci.get('ubsan', {})
        build_test = ci.get('build_test_ci', {})
        rows.append({
            'rank': candidate['rank'],
            'key': candidate['key'],
            'repository': candidate['repository'],
            'url': candidate['url'],
            'commit': candidate['commit'],
            'decision': eligibility['status'],
            'in_cohort': candidate['key'] in selected_set,
            'reason': eligibility['reason'],
            'reviewed_source': eligibility.get('reviewed_source', ''),
            'source_dir': manifest.get('source_dir', '.'),
            'cmake_args': ';'.join(manifest.get('cmake_args', [])),
            'build_test_ci': build_test.get('status', ''),
            'asan_ci': asan.get('status', ''),
            'ubsan_ci': ubsan.get('status', ''),
            'evidence': evidence_summary(manifest),
        })
    ledger = work / 'eligibility-ledger.csv'
    fields = list(rows[0]) if rows else ['rank']
    temporary = ledger.with_suffix('.csv.tmp')
    with temporary.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(ledger)
    frozen = {
        'schema_version': 1,
        'sampling': metadata,
        'target': TARGET,
        'admitted': cohort['admitted'],
        'exhausted_frame': cohort['exhausted'],
        'cutoff_rank': cutoff,
        'cohort': cohort['selected'],
        'ledger': str(ledger.relative_to(HERE)),
        'ledger_sha256': hashlib.sha256(ledger.read_bytes()).hexdigest(),
        'ledger_rows': len(rows),
        'decisions': {status: sum(1 for row in rows if row['decision'] == status)
                      for status in ('eligible', 'excluded', 'uncertain', 'unavailable')},
        'admission_rule': 'First 266 verifiably eligible candidates in the frozen draw. Earlier uncertainty and source unavailability are reported explicitly.',
        'unresolved_before_cutoff': cohort['unresolved_before_cutoff'],
        'complete': cohort['complete'],
        'frozen_at_utc': datetime.now(timezone.utc).isoformat(),
    }
    write_json(work / 'frozen-sample.json', frozen)
    print(f"Wrote {ledger} ({len(rows)} rows) and {work / 'frozen-sample.json'}.")


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text())


def freeze_queue(work):
    work.mkdir(parents=True, exist_ok=True)
    queue_path = work / 'queue.jsonl'
    metadata_path = work / 'sampling.json'
    digest = hashlib.sha256(FRAME.read_bytes()).hexdigest()
    if queue_path.is_file() and metadata_path.is_file():
        metadata = read_json(metadata_path)
        if metadata['frame_sha256'] != digest:
            raise ValueError('Source frame changed. Use a new work directory for a new study.')
        queue = queue_path.read_bytes()
        if hashlib.sha256(queue).hexdigest() != metadata['queue_sha256']:
            raise ValueError('Recorded queue checksum does not match.')
        return [json.loads(line) for line in queue.splitlines()]

    with FRAME.open(newline='', encoding='utf-8') as handle:
        candidates = sorted(csv.DictReader(handle), key=lambda row: row['repository'].casefold())
    keys = set()
    for candidate in candidates:
        name = candidate['repository']
        if (not REPOSITORY_NAME.fullmatch(name) or not COMMIT.fullmatch(candidate['commit']) or
                candidate['url'] != f'https://github.com/{name}' or name.casefold() in keys):
            raise ValueError(f'Invalid or duplicate repository in frame: {name!r}')
        keys.add(name.casefold())
    random.Random(SEED).shuffle(candidates)
    for rank, candidate in enumerate(candidates, 1):
        candidate['rank'] = rank
        candidate['key'] = f"{rank:04d}-" + candidate['repository'].replace('/', '--')
    queue = ''.join(json.dumps(row, sort_keys=True) + '\n' for row in candidates).encode()
    path = queue_path.with_suffix('.tmp')
    path.write_bytes(queue)
    path.replace(queue_path)
    write_json(metadata_path, {
        'seed': SEED,
        'draw': 'Python random.Random(seed).shuffle over repository names sorted by casefold',
        'python_version': sys.version.split()[0],
        'frame': str(FRAME.relative_to(HERE.parent)),
        'frame_size': len(candidates),
        'frame_sha256': digest,
        'queue_sha256': hashlib.sha256(queue).hexdigest(),
        'target': TARGET,
    })
    return candidates


def git(directory, *args, timeout=120):
    """Run git in its own process group so timeouts also stop network children."""
    command = [*MODERN_GIT, '-C', str(directory), *args]
    process = subprocess.Popen(command, text=True, errors='replace', stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=GIT_ENV, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise subprocess.TimeoutExpired(command, timeout)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
    return stdout


def checkout_candidate(work, candidate):
    destination = work / 'checkouts' / candidate['key']
    if destination.is_dir():
        if git(destination, 'rev-parse', 'HEAD', timeout=10).strip() != candidate['commit']:
            raise ValueError(f'Checkout is present at the wrong commit: {destination}')
        return destination

    temp = Path(tempfile.mkdtemp(prefix=f".{candidate['rank']:04d}-", dir=destination.parent))
    try:
        git(temp, 'init', '-q', timeout=10)
        git(temp, 'fetch', '-q', '--depth=1', '--no-tags', '--no-recurse-submodules',
            candidate['url'] + '.git', candidate['commit'],
            timeout=int(os.environ.get('STUDY_FETCH_TIMEOUT', '240')))
        git(temp, 'checkout', '-q', '--detach', candidate['commit'], '--', timeout=300)
        if git(temp, 'rev-parse', 'HEAD', timeout=10).strip() != candidate['commit']:
            raise ValueError('Fetched checkout does not match the pinned commit')
        temp.rename(destination)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return destination


def fetch_one(work, candidate):
    path = work / 'fetch' / (candidate['key'] + '.json')
    try:
        location = checkout_candidate(work, candidate)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        failure = {'rank': candidate['rank'], 'status': 'unavailable', 'reason': str(detail)[-1500:]}
        write_json(path, failure)
        return failure
    result = {'rank': candidate['rank'], 'status': 'fetched', 'commit': candidate['commit'],
              'checkout': str(location.relative_to(work))}
    write_json(path, result)
    return result


def parallel_candidates(work, candidates, worker, workers):
    counts = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(worker, work, candidate): candidate for candidate in candidates}
        for job in as_completed(jobs):
            candidate = jobs[job]
            result = job.result()
            status = result['status']
            counts[status] = counts.get(status, 0) + 1
            if sum(counts.values()) <= 10 or sum(counts.values()) % 25 == 0:
                print(f"{candidate['rank']:04d} {candidate['repository']} {status}; {counts}", flush=True)
    print(f'Completed {len(candidates)} entries: {counts}', flush=True)
