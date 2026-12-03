# Direct CMake and CTest cross-check

In this agent-assisted check, direct commands matched the study tool on all 15 project-and-mode combinations. The CTest inventory names, suite exit codes, and per-run passed, failed, skipped, and missing counts agreed across 45 suite runs and 234 test executions. The verbose build logs show the expected sanitizer flags on compile and link commands. [Comparison record](../results/validation/comparison.json)

| Repository | Pinned commit | Tests per suite | Baseline runs matched | ASan runs matched | UBSan runs matched |
| --- | --- | ---: | ---: | ---: | ---: |
| [stlink-org/stlink](../results/0024-stlink-org--stlink/result.json) | `34de09cf71cb` | 6 | 3/3 | 3/3 | 3/3 |
| [noirotm/flvmeta](../results/0030-noirotm--flvmeta/result.json) | `b358dd867af8` | 8 | 3/3 | 3/3 | 3/3 |
| [lemire/cbitset](../results/0036-lemire--cbitset/result.json) | `5abfc038260c` | 1 | 3/3 | 3/3 | 3/3 |
| [MaJerle/lwgps](../results/0063-MaJerle--lwgps/result.json) | `308c6d761fcb` | 1 | 3/3 | 3/3 | 3/3 |
| [nimaltd/ee24](../results/0078-nimaltd--ee24/result.json) | `700c1539a2d2` | 10 | 3/3 | 3/3 | 3/3 |

The check used the first five eligible projects in draw order with completed passing runs, no submodule or additional dependency recipe, and at most 30 seconds of recorded configuration, build, and CTest time across the three modes. The five demonstration projects were excluded. Direct CMake and CTest commands used the same pinned Debian ARM64 image, Clang 23 settings, and recorded project options. Each mode used an independent build and ran the existing suite three times with its test state reset. [Pinned plan](../results/validation/plan.json) · [Direct command harness](../results/validation/check.py) · [Guest log](../results/validation/guest.log)

This comparison checks the selected short, passing suites. Independent team review and diagnostic attribution remain separate methodology steps.
