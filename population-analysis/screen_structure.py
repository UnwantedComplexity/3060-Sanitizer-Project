#!/usr/bin/env python3
"""Static file screening only; never builds or executes downloaded projects."""
import argparse
import gzip
import hashlib
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import PurePosixPath
from census import HERE, RAW, api_graph, http_json, now, save

EXCLUDED = {
    'thirdparty', 'third_party', 'third-party', '3rdparty', '3rd_party',
    'external', 'extern', 'externals', 'vendor', 'vendors', 'vendored',
    'deps', 'dependencies', 'node_modules', 'submodules', '.git',
    'example', 'examples', 'sample', 'samples', 'fixture', 'fixtures',
    'testdata', 'doc', 'docs', 'documentation',
}
TEST_DIRS = set()  # CMake-based test harnesses are relevant even if the main build differs.
CTEST = re.compile(r'\b(enable_testing\s*\(|add_test\s*\(|include\s*\(\s*["\']?CTest(?:["\']|\s|\)))', re.I)


def first_party(path):
    return not (set(p.lower() for p in PurePosixPath(path).parts[:-1]) & EXCLUDED)


def entry_point(path):
    return first_party(path) and not (set(p.lower() for p in PurePosixPath(path).parts[:-1]) & TEST_DIRS)


def markers(text):
    text = re.sub(r'#\[(=*)\[.*?\]\1\]', '', text or '', flags=re.S)
    text = '\n'.join(line.split('#', 1)[0] for line in text.splitlines())
    return sorted(set(m.group(0) for m in CTEST.finditer(text)))


def api_rest(endpoint):
    key = hashlib.sha256(('REST:' + endpoint).encode()).hexdigest()
    cache = RAW / (key + '.json.gz')
    if cache.exists():
        try:
            with gzip.open(cache, 'rt') as f:
                return json.load(f)['response']
        except (EOFError, gzip.BadGzipFile, json.JSONDecodeError):
            cache.unlink()
    for attempt in range(5):
        try:
            status, data = http_json(endpoint)
        except Exception as e:
            status, data = 0, {'message': type(e).__name__ + ': ' + str(e)}
        if status == 200:
            with gzip.open(cache, 'wt') as f:
                json.dump({'retrieved_at': now(), 'endpoint': endpoint, 'response': data}, f)
            return data
        if attempt == 4:
            raise RuntimeError(f'{endpoint}: {data.get("message",status)}')
        time.sleep(min(2 ** (attempt+1), 30))


def files_in_tree(name, tree_oid):
    endpoint = f'repos/{name}/git/trees/{tree_oid}'
    data = api_rest(endpoint + '?recursive=1')
    if not data.get('truncated'):
        return data['tree']
    # Follow each top-level subtree independently when GitHub truncates a tree.
    root = api_rest(endpoint)
    collected = []
    for item in root['tree']:
        if item['type'] == 'tree':
            if item['path'].lower() in EXCLUDED:
                continue
            for nested in files_in_tree(name, item['sha']):
                entry = dict(nested)
                entry['path'] = item['path'] + '/' + entry['path']
                collected.append(entry)
        else:
            collected.append(item)
    return collected


def structure(record):
    repo = record['repository']
    out = HERE / 'structure-screen' / (repo['id'] + '.json')
    if out.exists():
        return json.loads(out.read_text())
    files = record.get('files') or {}
    workflow_entries = (files.get('workflows') or {}).get('entries', [])
    workflows = [e['name'] for e in workflow_entries if e['type'] == 'blob'
                 and e['name'].lower().endswith(('.yml', '.yaml'))]
    root_text = (files.get('cmake') or {}).get('text')
    result = {'repository': repo['nameWithOwner'], 'id': repo['id'],
              'commit': (repo.get('defaultBranchRef') or {}).get('target', {}).get('oid'),
              'workflow_files': workflows, 'has_actions_files': bool(workflows),
              'root_cmake': root_text is not None, 'cmake_entry_paths': [],
              'cmake_files': [], 'ctest_evidence': [], 'tree_checked': False}
    if not workflows:
        save(out, result)
        return result
    if root_text is not None:
        result['cmake_entry_paths'] = ['CMakeLists.txt']
        found = markers(root_text)
        if found:
            result['ctest_evidence'] = [{'path': 'CMakeLists.txt', 'markers': found}]
            save(out, result)
            return result
    branch = repo['defaultBranchRef']
    if not branch:
        result['error'] = 'No default branch'
    else:
        tree = files_in_tree(repo['nameWithOwner'], branch['target']['tree']['oid'])
        result['tree_checked'] = True
        all_cmake = [x for x in tree if x['type'] == 'blob' and first_party(x['path'])
                     and (PurePosixPath(x['path']).name == 'CMakeLists.txt'
                          or x['path'].lower().endswith('.cmake'))]
        result['cmake_entry_paths'] = [x['path'] for x in all_cmake
                                      if PurePosixPath(x['path']).name == 'CMakeLists.txt'
                                      and entry_point(x['path'])]
        result['cmake_files'] = [{'path': x['path'], 'oid': x['sha']} for x in all_cmake]
    save(out, result)
    return result


def source_priority(item):
    path = item['path'].lower()
    return (0 if path == 'cmakelists.txt' else
            1 if ('test' in path and path.endswith('cmakelists.txt')) else
            2 if 'ctest' in path else
            3 if path.endswith('cmakelists.txt') else 4, path.count('/'), path)


def fetch_sources(batch):
    parts = []
    for i, (record, item) in enumerate(batch):
        owner, name = record['repository'].split('/', 1)
        parts.append(f'r{i}: repository(owner:{json.dumps(owner)}, name:{json.dumps(name)}) {{'
                     f'blob: object(oid:{json.dumps(item["oid"])}) {{... on Blob {{text byteSize}}}}}}')
    data = api_graph('query {' + '\n'.join(parts) + ' rateLimit {cost remaining resetAt}}')['data']
    results = []
    for i, (record, item) in enumerate(batch):
        blob = (data.get(f'r{i}') or {}).get('blob')
        if not blob or blob.get('text') is None:
            results.append((record['id'], item, None))
        else:
            results.append((record['id'], item, markers(blob['text'])))
    return results


def source_screen(records):
    pending = {}
    for record in records:
        if record['cmake_entry_paths'] and not record['ctest_evidence'] and not record.get('source_scan_complete'):
            checked = set(record.get('source_files_checked', []))
            pending[record['id']] = [record, sorted([f for f in record['cmake_files']
                                                   if f['path'] not in checked], key=source_priority)]
    print(f'Projects needing CTest source checks: {len(pending)}', flush=True)
    while pending:
        round_items = []
        for record, items in pending.values():
            # Prioritize likely files, then increase the batch size as projects finish.
            take = max(4, min(80, 400 // len(pending)))
            round_items.extend((record, item) for item in items[:take])
            del items[:take]
        batches = [round_items[i:i+80] for i in range(0, len(round_items), 80)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for future in as_completed([pool.submit(fetch_sources, batch) for batch in batches]):
                for rid, item, found in future.result():
                    record = pending[rid][0]
                    record.setdefault('source_files_checked', []).append(item['path'])
                    if found is None:
                        record.setdefault('unreadable_source_files', []).append(item['path'])
                    elif found:
                        record['ctest_evidence'].append({'path': item['path'], 'markers': found})
        finished = []
        for rid, (record, items) in pending.items():
            if record['ctest_evidence'] or not items:
                record['source_scan_complete'] = not items
                finished.append(rid)
            save(HERE / 'structure-screen' / (rid + '.json'), record)
        for rid in finished:
            del pending[rid]
        print(f'CTest source checks remaining: {len(pending)}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--structure-only', action='store_true')
    args = parser.parse_args()
    folder = HERE / 'structure-screen'
    folder.mkdir(exist_ok=True)
    records = [json.loads(p.read_text()) for p in (HERE/'root-screen').glob('*.json')]
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(structure, record) for record in records]
        for future in as_completed(futures):
            results.append(future.result())
            if len(results) % 100 == 0:
                print(f'Structure screened: {len(results)}/{len(records)}', flush=True)
    if not args.structure_only:
        source_screen(results)
