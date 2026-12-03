# RQ2 attribution review packet

**34 repositories had at least one fresh-build-confirmed diagnostic attributed to unintended behavior.** That is **34/102 (33.3%)** among projects passing all three baseline suites and **34/92 (37.0%)** among projects reaching verified instrumented tests. Before attribution, 38 repositories had a confirmed diagnostic. These rates describe the study's pinned builds and existing test suites. [Study report](STUDY-REPORT.md)

| Attribution | Confirmed groups |
| --- | ---: |
| Unintended | 859 |
| Dependency | 30 |
| Documented | 14 |
| Unresolved | 1 |
| Deliberate negative test | 0 |
| Test artifact | 0 |
| **Total** | **904** |

Blosc/c-blosc accounts for 676 groups across its test cases. The RQ2 rates count each repository once. At the category level, a repository can appear in several rows. The most common categories among unintended findings are below. [All category counts](summary.json)

| Diagnostic category | Repositories |
| --- | ---: |
| LSan · memory leak | 19 |
| UBSan · incompatible indirect call | 10 |
| UBSan · left shift | 3 |
| UBSan · load of misaligned address | 3 |
| UBSan · null pointer passed as argument | 3 |
| UBSan · signed integer overflow | 3 |

## Agreement and adjudication

| Agreement before adjudication | Diagnostic groups | Batches with agreement on every group |
| --- | ---: | ---: |
| Initial review | 883/904 (97.7%) | 121/130 (93.1%) |
| After independent recoding | 903/904 (99.9%) | 129/130 (99.2%) |

Repeated disagreements led to clarifications on dependency ownership, documented behavior, and negative-test intent. The reviewers independently recoded the nine affected batches. The lead classified the one remaining disputed group as documented because the project explicitly acknowledges the behavior. One Rspamd Lua test group remains unresolved because the trace did not identify the allocation's owner. Other unintended groups already qualify Rspamd for the repository numerator. [Recoding record](../inputs/rq2-review/recoding.json) · [Adjudication](../inputs/rq2-review/adjudications.json)

For C078, the local vendoring notice and the corresponding upstream headers corroborated ownership of the bundled list code. [CCAN list header](https://github.com/rustyrussell/ccan/blob/master/ccan/list/list.h) · [CCAN container header](https://github.com/rustyrussell/ccan/blob/master/ccan/container_of/container_of.h)

## How the evidence was reviewed

Two agents independently classified the groups using the same guide. The lead checked the links to the original evidence, examined disagreements against the logs and pinned source, and made the final decisions. Human team calibration and validation remain outstanding. [Review guide](../inputs/review-guide.md)

The 904 groups were organized into 130 batches by repository, sanitizer, source location, and diagnostic type. Each group kept its original ID and named test. Reviewers checked the stack and test context before reusing a rationale across groups. Every group had a matching named test in its retained JUnit records and matching diagnostic output in the initial and fresh-build CTest logs. The lead verified cached source files against their recorded pins wherever the files were available. For four batches in one repository, a pinned Git submodule entry established dependency ownership even though its source files were absent from the cache.

A project or project-test diagnostic qualified as unintended when the source and test evidence supported its attribution and review found no documentation or test intent that explained the behavior. A test that intentionally passes invalid input can still expose an unintended cleanup error. A documented effect stays documented even when the test suite fails because of the sanitizer report. For example, the libuv source and test tie two reports in batch C084 to an allocation that the API documentation explicitly describes. [Pinned libuv documentation](https://github.com/libuv/libuv/blob/ac325226bd37e9ca978694dd01b7cf600f05a339/docs/src/errors.rst#L356-L359)

## Evidence for team review

The case index contains the pinned repository, result path relative to the Study folder, and original signatures for every group. Within a result, entries bearing the signature identify the affected test, log, and line for each occurrence. The corresponding JUnit file records the test outcome and can truncate console output, so the CTest log is the source for the full diagnostic.

| Artifact | Contents |
| --- | --- |
| [Case index](../inputs/rq2-review/case-index.json) | Batch, commit, result path, and group signatures without attribution labels |
| [Diagnostic index](diagnostic-groups.json) | Signature, run evidence link, recurrence, applied attribution |
| [Reviewer A](../inputs/rq2-review/reviewer-a.json) and [Reviewer B](../inputs/rq2-review/reviewer-b.json) | Independent group labels and supporting reasons |
| [Recoding record](../inputs/rq2-review/recoding.json) | Initial disagreements and the rule clarifications |
| [Adjudications](../inputs/rq2-review/adjudications.json) | Lead decision and rationale after recoding |
| [Repository table](repositories.csv) and [study summary](summary.json) | Deduplicated RQ2 counts and per-repository outcomes |

The case index supports independent review before team members open the classified records. The report command accepts their decisions through `--reviews-a`, `--reviews-b`, `--adjudications`, and `--review-provenance human`. The `--out` option gives their review a separate report directory.
