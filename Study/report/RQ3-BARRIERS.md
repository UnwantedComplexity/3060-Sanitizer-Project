# RQ3 · Integration barriers

The review classified the first evidenced barrier in each attempted arm. Baseline rates use all 266 admitted repositories. Each sanitizer uses the 102 repositories that passed baseline. A failing suite can still execute successfully and report a sanitizer finding.

| Primary classification | Baseline | ASan | UBSan |
| --- | ---: | ---: | ---: |
| Build configuration | 46/266 (17.3%) | 8/102 (7.8%) | 8/102 (7.8%) |
| Dependencies or environment | 86/266 (32.3%) | 2/102 (2.0%) | 2/102 (2.0%) |
| Test discovery or execution | 32/266 (12.0%) | 2/102 (2.0%) | 2/102 (2.0%) |
| No integration barrier | 102/266 (38.3%) | 90/102 (88.2%) | 89/102 (87.3%) |
| Unresolved | 0/266 (0.0%) | 0/102 (0.0%) | 1/102 (1.0%) |

The two independent agent reviews initially agreed on 454/470 arms. They clarified how to code external prerequisites and repeated phase time limits, then independently recoded the disputed arms. Agreement reached 470/470. [Barrier ledger](barriers.csv) · [Recoding record](../inputs/rq3-review/recoding.json)

Sanitizer findings were the sole explanation for suite failure in 24 ASan and 28 UBSan arms. The table counts those arms as having no integration barrier. [Counts by phase and agreement](rq3-summary.json)

## Reliability and cost

| Measure | ASan | UBSan |
| --- | ---: | ---: |
| Passed all three comparable suites | 66 | 61 |
| Mixed results with at least one clean pass | 0 | 0 |
| Paired runtime median ratio to baseline | 1.77× | 1.11× |

The runtime comparison uses the median of the repository-level ratios across identical suites that passed all three runs in both configurations. The ledger keeps diagnostic-only failures separate.

## RQ4 case pool

The draw identified 20 qualifying sanitizer arms and selected 5 of 11 repositories using seed 306004. [Frozen case list](../inputs/rq4-cases.json) · [Selection protocol](../inputs/rq4-protocol.md)
