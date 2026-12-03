# RQ1 · Adoption validation

An independent agent screened 1,614 pinned workflow files across all 266 repositories and traced candidate build-to-test paths through the referenced scripts and CMake files. The independent review and original labels agreed on 455/532 (85.5%) decisions. Recoding the 77 initial differences raised agreement to 466/532 (87.6%) before lead reconciliation. The lead reconciled the remaining 66 differences using the pinned evidence. [Independent review](../inputs/rq1-review/independent-review.json) · [Recoding record](../inputs/rq1-review/recoding.json) · [Adjudications](../inputs/rq1-review/adjudications.json)

| Sanitizer | Original configured | Final configured | Final uncertain | Final absent |
| --- | ---: | ---: | ---: | ---: |
| ASan | 83 | 89 | 6 | 171 |
| UBSan | 73 | 76 | 8 | 182 |
| Either | 85 | 90 | 6 | 170 |

A configured label requires a trace from instrumentation to an ordinary test of the instrumented build. Build-only checks and standalone fuzzing are excluded. UBSan subchecks alone are recorded separately from a configuration that enables the undefined group. Opaque relevant workflow handoffs remain uncertain. These labels measure configuration at the pinned commit.

The lead retained pocketpy's ASan label because its CI calls the build script that instruments the executable and then runs its tests. For utf8.h, the pinned Clang lane builds registered tests when the runtime probe passes. A fresh CTest fixture confirmed that the first `--rerun-failed` invocation can execute registered tests, resolving the ambiguity for a fresh CI build. [CTest probe](../results/validation/ctest-fresh/probe.log) · [CTest manual](https://cmake.org/cmake/help/latest/manual/ctest.1.html#cmdoption-ctest-rerun-failed)
