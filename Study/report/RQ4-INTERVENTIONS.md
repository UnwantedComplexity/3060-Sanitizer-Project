# RQ4 · Configuration interventions

The frozen draw selected 5 repositories. Each original configuration ran in 3 fresh Debian guests. Where evidence supported a change, the modified configuration also ran in 3 fresh guests with the same baseline reference. A complete suite required verified instrumentation, matching recorded dependency revisions, the intended test inventory, and a recorded outcome for every test.

| Repository | Sanitizer | Original complete | Modified complete | Modified clean | Assessment |
| --- | --- | ---: | ---: | ---: | --- |
| OpenMathLib/OpenBLAS | UBSan | 0/3 | 3/3 | 0/3 | Enabled |
| hatari/hatari | ASan | 0/3 | 3/3 | 3/3 | Enabled |
| json-c/json-c | UBSan | 0/3 | 0/3 | 0/3 | Barrier persisted |
| szcompressor/SZ3 | UBSan | 3/3 | — | — | Original barrier did not recur |
| bdwgc/bdwgc | UBSan | 0/3 | 3/3 | 3/3 | Enabled |

## Case notes

### OpenMathLib/OpenBLAS · UBSan

All three original builds failed while linking Fortran test drivers to the instrumented C library. After linking those drivers against the Clang UBSan runtime, every modified trial reported outcomes for all 124 tests. In each trial 109 passed and the other 15 reported UBSan diagnostics. The initial linkage trials also exposed a verification error. The original gate treated 117 assembly compilations as C commands. The corrected gate records assembly separately and verified all 5,105 C compile commands and both Clang links in the final trials. The original builds had already failed before the gate was reached.

Recorded case-specific work took approximately 2 agent minutes.
The modified complete suites had a median runtime of 11.36s.

[before 1](../results/interventions/0120-OpenMathLib--OpenBLAS/before/trial-1/result.json) · [before 2](../results/interventions/0120-OpenMathLib--OpenBLAS/before/trial-2/result.json) · [before 3](../results/interventions/0120-OpenMathLib--OpenBLAS/before/trial-3/result.json) · [after 1](../results/interventions/0120-OpenMathLib--OpenBLAS/after/trial-1/result.json) · [after 2](../results/interventions/0120-OpenMathLib--OpenBLAS/after/trial-2/result.json) · [after 3](../results/interventions/0120-OpenMathLib--OpenBLAS/after/trial-3/result.json) · [Configuration](../inputs/rq4-interventions/0120-OpenMathLib--OpenBLAS.json) · [Supporting evidence](../results/interventions/0120-OpenMathLib--OpenBLAS/initial-linkage-check/trial-1/result.json)

### hatari/hatari · ASan

All three original builds stopped at the same generated CPU-emulator compile boundary and reached the 900-second limit. The compile-job pool completed each build in 124–132 seconds and all three matching 98-test suites passed. The 4 GiB memory limit and compiler instrumentation stayed fixed.

Recorded case-specific work took approximately 4 agent minutes.
The modified complete suites had a median runtime of 7.82s.

[before 1](../results/interventions/0210-hatari--hatari/before/trial-1/result.json) · [before 2](../results/interventions/0210-hatari--hatari/before/trial-2/result.json) · [before 3](../results/interventions/0210-hatari--hatari/before/trial-3/result.json) · [after 1](../results/interventions/0210-hatari--hatari/after/trial-1/result.json) · [after 2](../results/interventions/0210-hatari--hatari/after/trial-2/result.json) · [after 3](../results/interventions/0210-hatari--hatari/after/trial-3/result.json) · [Configuration](../inputs/rq4-interventions/0210-hatari--hatari.json) · [Supporting evidence](../results/interventions/0210-hatari--hatari/resource-observations.json)

### json-c/json-c · UBSan

The original and modified configurations each ran 30 tests successfully in every trial. The allocator-interposition fixture reached its 120-second timeout in all six trials. Shared runtime linkage alone did not resolve the fixture failure, so no trial completed the intended 31-test suite.

Recorded case-specific work took approximately 2 agent minutes.

[before 1](../results/interventions/0309-json-c--json-c/before/trial-1/result.json) · [before 2](../results/interventions/0309-json-c--json-c/before/trial-2/result.json) · [before 3](../results/interventions/0309-json-c--json-c/before/trial-3/result.json) · [after 1](../results/interventions/0309-json-c--json-c/after/trial-1/result.json) · [after 2](../results/interventions/0309-json-c--json-c/after/trial-2/result.json) · [after 3](../results/interventions/0309-json-c--json-c/after/trial-3/result.json) · [Configuration](../inputs/rq4-interventions/0309-json-c--json-c.json)

### szcompressor/SZ3 · UBSan

All three original configurations passed the matching 90-test UBSan suite. Configure took 0.88–0.99 seconds, compared with the historical 240-second timeouts. The fresh results provided no basis for a specific modification, so this case has no after comparison.

Recorded case-specific work took approximately 5 agent minutes.
The original complete suites had a median runtime of 6.18s.

[before 1](../results/interventions/0201-szcompressor--SZ3/before/trial-1/result.json) · [before 2](../results/interventions/0201-szcompressor--SZ3/before/trial-2/result.json) · [before 3](../results/interventions/0201-szcompressor--SZ3/before/trial-3/result.json) · [Supporting evidence](../results/0201-szcompressor--SZ3/result.json)

### bdwgc/bdwgc · UBSan

All three original strict shared-library links failed before tests could run. The shared UBSan runtime resolved the link and loaded successfully. All three modified trials passed all 18 intended tests.

Recorded case-specific work took approximately 1 agent minutes.
The modified complete suites had a median runtime of 3.44s.

[before 1](../results/interventions/0270-bdwgc--bdwgc/before/trial-1/result.json) · [before 2](../results/interventions/0270-bdwgc--bdwgc/before/trial-2/result.json) · [before 3](../results/interventions/0270-bdwgc--bdwgc/before/trial-3/result.json) · [after 1](../results/interventions/0270-bdwgc--bdwgc/after/trial-1/result.json) · [after 2](../results/interventions/0270-bdwgc--bdwgc/after/trial-2/result.json) · [after 3](../results/interventions/0270-bdwgc--bdwgc/after/trial-3/result.json) · [Configuration](../inputs/rq4-interventions/0270-bdwgc--bdwgc.json)

The before-and-after outcomes apply to these cases and the pinned Debian ARM64 image. A reported sanitizer finding can coexist with successful integration. Runtime comparisons refer to complete CTest suites.

[Frozen draw](../inputs/rq4-cases.json) · [Trial summary](rq4-summary.json) · [Selection protocol](../inputs/rq4-protocol.md)
