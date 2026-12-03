# Corrected sanitizer study

The draw-order audit admitted 266 repositories with verified eligibility through draw rank 334. The audit excluded 67 candidates. The source at rank 67 was unavailable, so its eligibility remains unresolved. The results describe the 266 verified, accessible repositories.

266 of 266 admitted repositories have a recorded run outcome under the current build settings. Baseline barrier counts by phase are build (40), configure (51), dependencies (9), instrumentation (7), inventory (13), test (44). The [repository table](repositories.csv) traces each decision to its pinned manifest and available experiment record.

## RQ1 · Configured sanitizer adoption

| Sanitizer | Configured | Absent | Uncertain |
| --- | ---: | ---: | ---: |
| ASan | 89/266 (33.5%) | 171 | 6 |
| UBSan | 76/266 (28.6%) | 182 | 8 |
| Either | 90/266 (33.8%) | 170 | 6 |

Configured cases have pinned workflow evidence connecting an instrumented build to a project unit, integration, or smoke test. The classifications measure workflow configuration at a fixed commit and exclude standalone fuzzing or build-only jobs. Targeted agent reviews traced additional pinned workflow and build evidence for 185 repositories. Unresolved conditions, commands, or action implementations remain uncertain. The configured share for either sanitizer could range from 33.8% to 36.1%, depending on the unresolved cases. An independent agent reviewed all pinned workflows, and the lead reconciled differences against the source evidence. [Adoption review](RQ1-VALIDATION.md) [ci-review.json](../inputs/ci-review.json) · [ci-review-early.json](../inputs/ci-review-early.json) · [ci-review-late.json](../inputs/ci-review-late.json) · [adjudications.json](../inputs/rq1-review/adjudications.json)

## RQ2 · Additional sanitizer observations

| Stage | Repositories |
| --- | ---: |
| Passed all three baseline suites | 102/266 (38.3%) |
| Reached verified ASan execution | 91/102 (89.2%) |
| Reached verified UBSan execution | 91/102 (89.2%) |
| Reached either instrumented suite | 92/102 (90.2%) |
| Had a matching initial and confirmation observation, among baseline-passing repositories | 38/102 (37.3%) |
| Had a matching initial and confirmation observation, among instrumented repositories | 38/92 (41.3%) |

Reconciled reviewers classified repeated reports as unintended in **34/102 (33.3%)** baseline-passing repositories and **34/92 (37.0%)** repositories reaching instrumented tests.

Among the matching groups, 901 appeared in all three initial runs and 3 recurred after appearing in one or two. A further 8 groups lacked a confirmation match. 10 observations lacked a comparable signature. A source location can contribute multiple groups when several CTest tests report it. The repository-level measure counts each repository once. The [review index](diagnostic-groups.json) links group signatures to the run records. The leading unintended categories by repository were LSan memory leak (19) and UBSan incompatible indirect call (10).

| Attribution | Confirmed diagnostic groups |
| --- | ---: |
| Unintended | 859 |
| Documented | 14 |
| Deliberate negative | 0 |
| Dependency | 30 |
| Test artifact | 0 |
| Unresolved | 1 |

The [RQ2 review packet](RQ2-REVIEW-PACKET.md) records the evidence mapping, adjudications, and repository-level category counts.

The baseline denominator includes repositories that later encountered sanitizer barriers. The instrumented denominator describes projects where instrumentation checks passed, the test inventory and observed CMake dependency commits matched baseline, and CTest recorded actual tests. We could compare Git revisions where the builds recorded them. Tarballs and other download methods remain a limitation. Two independent agent reviews agreed on 903/904 (99.9%) paired decisions in the final review round. The lead adjudicated 1 group decision. The team's human validation remains outstanding.

## RQ3 · Integration barriers

Dependencies or the environment blocked 86/266 (32.3%) baseline attempts. Build configuration was the most common identified sanitizer-specific barrier, affecting 8/102 (7.8%) ASan and 8/102 (7.8%) UBSan arms. [Barrier analysis](RQ3-BARRIERS.md)

## RQ4 · Configuration interventions

Small configuration changes enabled repeatable instrumented test execution in 3 of 5 frozen cases. The cases were selected to span observed integration barriers. Each result describes its pinned project and study environment. [Before-and-after results](RQ4-INTERVENTIONS.md)

## Replication

The package contains the pinned manifests, build inputs, trial records, and review ledgers. [Replication guide](../REPLICATION.md)
