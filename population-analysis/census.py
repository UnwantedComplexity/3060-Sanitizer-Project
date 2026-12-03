#!/usr/bin/env python3
"""Read-only GitHub repository census using the user's existing gh login."""
import argparse
import gzip
import hashlib
import http.client
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, local
from urllib.request import Request, urlopen
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
RAW = HERE / 'api-responses'
RAW.mkdir(exist_ok=True)
BASE = 'language:C pushed:>=2026-05-11 is:public fork:false archived:false'
FIELDS = '''id nameWithOwner url stargazerCount pushedAt isArchived isFork
primaryLanguage {name} licenseInfo {spdxId}
defaultBranchRef {name target {oid ... on Commit {tree {oid}}}}'''
_TOKEN = None
_TOKEN_LOCK = Lock()
_CONNECTIONS = local()
_REQUEST_LOCK = Lock()
_LAST_REQUEST = 0.0


def http_json(endpoint, payload=None):
    # The credential stays in memory; it is never logged or written to artifacts.
    global _TOKEN
    with _TOKEN_LOCK:
        if _TOKEN is None:
            _TOKEN = subprocess.check_output(
                ['gh', 'auth', 'token', '--hostname', 'github.com'], text=True).strip()
    headers = {'Authorization': 'Bearer ' + _TOKEN,
               'Accept': 'application/vnd.github+json', 'User-Agent': 'COIS-3060H-population-study'}
    body = json.dumps(payload).encode() if payload is not None else None
    if body is not None:
        headers['Content-Type'] = 'application/json'
    global _LAST_REQUEST
    with _REQUEST_LOCK:
        time.sleep(max(0, 0.08 - (time.monotonic() - _LAST_REQUEST)))
        _LAST_REQUEST = time.monotonic()
    if not getattr(_CONNECTIONS, 'connection', None):
        _CONNECTIONS.connection = http.client.HTTPSConnection('api.github.com', timeout=10)
    connection = _CONNECTIONS.connection
    try:
        if connection.sock is None:
            connection.connect()
            connection.sock.settimeout(45)
        connection.request('POST' if body is not None else 'GET',
                           '/' + endpoint.lstrip('/'), body=body, headers=headers)
        response = connection.getresponse()
        content = response.read()
        if response.getheader('Content-Encoding') == 'gzip':
            content = gzip.decompress(content)
        return response.status, json.loads(content)
    except Exception:
        connection.close()
        _CONNECTIONS.connection = None
        raise


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def api_graph(query, variables=None):
    payload = {'query': query, 'variables': variables or {}}
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    cache = RAW / (key + '.json.gz')
    if cache.exists():
        try:
            with gzip.open(cache, 'rt') as f:
                return json.load(f)['response']
        except (EOFError, gzip.BadGzipFile, json.JSONDecodeError):
            cache.unlink()
    for attempt in range(5):
        started = now()
        try:
            status, result = http_json('graphql', payload)
        except Exception as e:
            status, result = 0, {'message': type(e).__name__ + ': ' + str(e)}
        errors = result.get('errors', [])
        if status == 200 and not errors:
            with gzip.open(cache, 'wt') as f:
                json.dump({'retrieved_at': started, 'request': payload,
                           'response': result}, f)
            return result
        message = json.dumps(errors) if errors else result.get('message', str(status))
        print(f'API retry {attempt + 1}: {message}', flush=True)
        if 'suspended' in message.lower() or 'credentials' in message.lower():
            raise RuntimeError(message)
        time.sleep(min(2 ** (attempt + 1), 30))
    raise RuntimeError('GitHub request failed: ' + message)


def search(q, first=1, after=None):
    query = '''query($q:String!, $first:Int!, $after:String) {
      search(query:$q, type:REPOSITORY, first:$first, after:$after) {
        repositoryCount pageInfo {endCursor hasNextPage}
        nodes {... on Repository {''' + FIELDS + '''}}
      } rateLimit {cost remaining resetAt}
    }'''
    return api_graph(query, {'q': q, 'first': first, 'after': after})['data']['search']


def enumerate_repos():
    path = HERE / 'enumeration.json'
    if path.exists():
        return json.loads(path.read_text())
    started = now()
    root = search(BASE + ' stars:>100')
    print(f'Initial authenticated candidate count: {root["repositoryCount"]}', flush=True)
    leaves = []

    def partition(lo, hi):
        stars = f'{lo}..{hi}' if hi else f'>={lo}'
        q = BASE + f' stars:{stars} sort:stars-asc'
        count = search(q)['repositoryCount']
        if count > 900:
            if hi is None:
                mid = lo * 2
            else:
                mid = (lo + hi) // 2
            if mid == hi:
                raise RuntimeError('Single star value exceeds search cap; date partition needed')
            partition(lo, mid)
            partition(mid + 1, hi)
        else:
            leaves.append({'query': q, 'expected_count': count})

    for lo, hi in [(101, 200), (201, 500), (501, 1000), (1001, 2000),
                   (2001, 5000), (5001, 10000), (10001, None)]:
        partition(lo, hi)
    def fetch_leaf(leaf):
        cursor = None
        items = {}
        counts = []
        while True:
            page = search(leaf['query'], first=100, after=cursor)
            counts.append(page['repositoryCount'])
            for item in page['nodes']:
                if not item:
                    continue
                items[item['id']] = item
            if not page['pageInfo']['hasNextPage']:
                break
            cursor = page['pageInfo']['endCursor']
        leaf['page_counts'] = counts
        leaf['retrieved_unique'] = len(items)
        return leaf, items

    repos = {}
    duplicates = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fetch_leaf, leaf) for leaf in leaves]
        for future in as_completed(futures):
            leaf, items = future.result()
            for key, item in items.items():
                if key in repos:
                    duplicates.append(item['nameWithOwner'])
                repos[key] = item
            print(f'Enumerated {len(repos)} unique; partition {len(items)}/{leaf["expected_count"]}', flush=True)
    result = {'started_at': started, 'completed_at': now(), 'base_query': BASE + ' stars:>100',
              'initial_api_count': root['repositoryCount'], 'partitions': leaves,
              'duplicate_observations': duplicates,
              'repositories': sorted(repos.values(), key=lambda r: r['nameWithOwner'].lower())}
    save(path, result)
    return result


def screen_root(repos):
    folder = HERE / 'root-screen'
    folder.mkdir(exist_ok=True)
    pending = [r for r in repos if not (folder / (r['id'] + '.json')).exists()]
    def fetch_batch(batch):
        selections = []
        for i, repo in enumerate(batch):
            branch = repo['defaultBranchRef']
            if not branch:
                continue
            sha = branch['target']['oid']
            owner, name = repo['nameWithOwner'].split('/', 1)
            selections.append(f'''r{i}: repository(owner:{json.dumps(owner)}, name:{json.dumps(name)}) {{
              root: object(expression:{json.dumps(sha + ':')}) {{... on Tree {{entries {{name type oid}}}}}}
              workflows: object(expression:{json.dumps(sha + ':.github/workflows')}) {{
                ... on Tree {{entries {{name type oid object {{... on Blob {{text byteSize}}}}}}}}
              }}
              cmake: object(expression:{json.dumps(sha + ':CMakeLists.txt')}) {{... on Blob {{text byteSize}}}}
            }}''')
        query = 'query {' + '\n'.join(selections) + ' rateLimit {cost remaining resetAt}}'
        data = api_graph(query)['data']
        for i, repo in enumerate(batch):
            save(folder / (repo['id'] + '.json'), {'repository': repo, 'files': data.get(f'r{i}')})
        return len(batch), data['rateLimit']['remaining']

    finished = len(repos) - len(pending)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fetch_batch, pending[start:start+40])
                   for start in range(0, len(pending), 40)]
        for future in as_completed(futures):
            count, quota = future.result()
            finished += count
            print(f'Root/workflow inspection: {finished}/{len(repos)}; quota {quota}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--enumerate-only', action='store_true')
    args = parser.parse_args()
    enumeration = enumerate_repos()
    if not args.enumerate_only:
        screen_root(enumeration['repositories'])
