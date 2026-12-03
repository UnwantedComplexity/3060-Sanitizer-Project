# CMake/CTest sanitizer study

The study examines configured sanitizer adoption, additional findings from existing CTest suites, integration barriers, and targeted configuration changes. The cohort follows the seed-3060 draw from the 855 candidates in [the screened frame](../population-analysis/cmake-ctest-frame.csv). The five-project pilot is tracked in its own directory. [Study report](report/STUDY-REPORT.md)

## Find a repository

1. Open [the eligibility ledger](inputs/eligibility-ledger.csv) and look up the repository name. Its key contains the draw rank.
2. Open `inputs/manifests/<key>.json` for the pinned revision, CMake source directory, build options, and CI evidence. [Recipes](inputs/recipes.json) record any additional setup applied to the pinned revision.
3. Open `results/<key>/result.json` for the run settings and all mode outcomes. Its log files are relative to that repository's result folder. The [study report](report/STUDY-REPORT.md) links the cohort and execution counts to the generated tables.

| Path | Contents |
| --- | --- |
| `inputs/` | Frozen draw, qualification decisions, build recipes, and review inputs |
| `environment/` | Debian image digest, tooling and package versions, and image preparation |
| `tools/` | Qualification and CI inspection, experiment controller and guest runner, analysis |
| `results/` | Corrected per-repository outcomes and supporting records |
| `report/` | Generated Markdown and tabular analysis |
| `.cache/` | Downloaded pinned checkouts and temporary verification work |

## Workflow

From this directory:

```sh
python3 study.py audit --help
python3 study.py run --dry-run
python3 study.py run
python3 study.py status
python3 study.py barriers
python3 study.py intervention-report
python3 study.py report
```

Use `audit --retry-missing` to recover uncached pins. Use `run --keys` to select a comma-separated list of audited repository keys for a targeted run. A completed result is reused if its commit, build recipe, and environment match. `run --refresh-changed` archives superseded attempts under `results/.previous/` before rerunning them. `run --help` shows the image, input, and resource options.

The controller uses a fresh Debian ARM64 guest per repository with the image's default account and standard network access. The image inventory records Debian package versions. A pinned recipe can add project-specific packages, build targets, CMake options, or a CTest subdirectory. Libuv uses the existing non-root guest account required by its test executable. The libssh2 recipe starts its upstream Docker test fixture inside the guest.

The runner prepares the pinned source and submodules once, then builds independent baseline, ASan, and UBSan variants with Clang 23. It checks compiler/linker instrumentation and compares the CTest inventory. A complete, passing baseline is required in all three runs. Each sanitizer then gets three ordinary suite runs, with a clean-build check for a reported diagnostic. The JSON records distinguish setup failures, verified execution, and matching observations.

The report describes coverage as the run progresses. The [direct CMake and CTest cross-check](report/validation.md) records the technical comparison. The report command uses the saved agent attribution for the corrected cohort. The [RQ2 review packet](report/RQ2-REVIEW-PACKET.md) links the decisions to their evidence and explains how the team can validate them using the [review guide](inputs/review-guide.md). Run `python3 study.py report --help` for review-file options.

The barrier report uses the two saved RQ3 reviews and checks the frozen RQ4 draw. The intervention runner compares original and modified configurations in separate fresh guests for the selected cases. The [replication guide](REPLICATION.md) covers evidence verification, source retrieval, and exact image reuse.
