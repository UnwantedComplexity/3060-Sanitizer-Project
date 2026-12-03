#!/usr/bin/env python3
"""Validate the census and calculate sample sizes for the recorded frames."""
import csv
import json
import math
from pathlib import Path
from census import HERE, save, now
from screen_structure import EXCLUDED, TEST_DIRS

enumeration = json.loads((HERE/'enumeration.json').read_text())
workflows = json.loads((HERE/'workflows.json').read_text())
rows = []
pending = []
for repo in enumeration['repositories']:
    rid = repo['id']
    path = HERE/'structure-screen'/(rid+'.json')
    if not path.exists():
        pending.append(repo['nameWithOwner'] + ': structure')
        continue
    data = json.loads(path.read_text())
    definitions = workflows[rid]['workflows']
    valid = [w for w in definitions if w.get('has_trigger') and w.get('jobs')]
    cmake = bool(data['cmake_entry_paths'])
    ctest = bool(data['ctest_evidence'])
    if cmake and not ctest and not data.get('source_scan_complete'):
        pending.append(repo['nameWithOwner'] + ': CTest source scan')
    row = {
        'repository': repo['nameWithOwner'], 'url': repo['url'],
        'commit': data['commit'], 'stars': repo['stargazerCount'],
        'pushed_at': repo['pushedAt'], 'primary_language': (repo['primaryLanguage'] or {}).get('name'),
        'actions_files_present': data['has_actions_files'], 'actions_configured': bool(valid),
        'workflow_files': '; '.join(w['file'] for w in valid),
        'root_cmake': data['root_cmake'],
        'cmake_entry_found': cmake if data['has_actions_files'] else None,
        'cmake_entry_paths': '; '.join(data['cmake_entry_paths']),
        'ctest_indicator_found': ctest if data['has_actions_files'] else None,
        'ctest_evidence_paths': '; '.join(x['path'] for x in data['ctest_evidence']),
        'unreadable_cmake_files': '; '.join(data.get('unreadable_source_files', [])),
    }
    rows.append(row)
if pending:
    print(f'Not final: {len(pending)} records still need screening.')
    print('\n'.join(pending[:10]))
    raise SystemExit(2)
assert len(rows) == len({r['repository'].lower() for r in rows})
assert all(r['primary_language']=='C' and r['stars']>100 for r in rows)
assert not enumeration['duplicate_observations']
assert all(p['expected_count']==p['retrieved_unique'] for p in enumeration['partitions'])

stages = [
    ('C, stars, recent activity', rows),
    ('Also configured GitHub Actions', [r for r in rows if r['actions_configured']]),
    ('Also CMake entry files', [r for r in rows if r['actions_configured'] and r['cmake_entry_found']]),
    ('Also CTest indicators', [r for r in rows if r['actions_configured'] and r['cmake_entry_found'] and r['ctest_indicator_found']]),
]
n0 = 1.96**2*0.5*0.5/0.05**2
calculated = []
for name, group in stages:
    N = len(group)
    value = N*n0/(N+n0-1) if N else 0
    calculated.append({'stage': name, 'population': N, 'unrounded_sample_size': value,
                       'sample_size': math.ceil(value)})
    print(f'{name}: N={N}, n={value:.6f}, rounded={math.ceil(value)}')
for filename, group in [('repositories.csv', rows), ('cmake-ctest-frame.csv', stages[-1][1])]:
    with (HERE/filename).open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(group)
save(HERE/'sample-size.json', {'confidence':0.95, 'z':1.96, 'assumed_proportion':0.5,
     'margin_of_error':0.05, 'n0':n0, 'large_population_sample_size':math.ceil(n0), 'frames':calculated})
save(HERE/'census-summary.json', {'enumeration_started_at':enumeration['started_at'],
     'enumeration_completed_at':enumeration['completed_at'], 'screening_completed_at':now(),
     'query':enumeration['base_query'], 'unique_repositories':len(rows),
     'search_partitions':len(enumeration['partitions']),
     'partition_count_discrepancies':0, 'duplicates':0,
     'workflow_file_count':sum(r['actions_files_present'] for r in rows),
     'workflow_definition_count':sum(r['actions_configured'] for r in rows),
     'ctest_frame_with_root_cmake':sum(r['root_cmake'] for r in stages[-1][1]),
     'ctest_frame_without_root_cmake':sum(not r['root_cmake'] for r in stages[-1][1]),
     'unreadable_source_records':[r['repository'] for r in rows if r['unreadable_cmake_files']],
     'frames':calculated})
save(HERE/'screening-rules.json', {'description':'Static source-file screening, not build execution or verified CI run history.',
     'workflow_rule':'At least one .yml/.yaml in .github/workflows that parses to a mapping with on and a nonempty jobs mapping.',
     'cmake_rule':'CMakeLists.txt at root or nested outside the excluded directory components; CMake-based test harnesses under test directories are included.',
     'ctest_rule':'An uncommented enable_testing(...), add_test(...), or include(CTest) marker in CMakeLists.txt or a .cmake file outside excluded directory components.',
     'excluded_directory_components':sorted(EXCLUDED), 'entry_point_test_only_exclusions':sorted(TEST_DIRS),
     'read_strategy':'Root files first; recursive trees with subtree fallback on truncation; source scans stop after positive CTest evidence.',
     'manual_eligibility_limit':'Directory exclusions are a heuristic. Project ownership, actual CI build/test purpose, reachable tests, Linux feasibility and infrastructure requirements remain to be validated.'})
