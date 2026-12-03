# Sanitizer testing in open-source C projects

**COIS-3060H · Project progress report**  
Paul Olteanu, Isaiah Guzman, Jashua Omoit, and Eunice Oladele

## Progress to date

We ran the Python tool on 266 eligible C projects using Clang 23, CMake, Ninja, and CTest on Debian ARM64. After three passes without sanitizers, it attempted separate AddressSanitizer (ASan) and UndefinedBehaviorSanitizer (UBSan) builds at the same commit. It verified instrumentation and test inventories, ran each suite three times, and checked whether diagnostics recurred in fresh builds. Direct CMake/CTest commands matched its test inventories, exit codes, and outcome counts across 45 suite runs and 234 test executions in five projects with short, passing suites.

The November 2026 GitHub API search found 6,586 public C repositories with over 100 stars and a push in the previous six months, excluding forks and archives. Screening for CMake/CTest and GitHub Actions left 855 candidates, giving a sample-size target of 266. In seeded draw order, we verified project-owned CTest tests, a build or test workflow, and Linux support. We admitted 266, excluded 67, and could not assess one.

The dataset and container image was not pushed to the GitHub repo as it exceeded the maximum allowable file size.

## Results so far

- **RQ1 · Continuous integration (CI) adoption.** ASan or UBSan was configured for ordinary tests in **90/266 projects (33.8%)**. Six workflow classifications remain uncertain.
- **RQ2 · Additional diagnostics.** Of 102 projects with passing baselines, 92 reached instrumented tests and 38 reproduced a diagnostic in a fresh build. **34/102 (33.3%)** had at least one diagnostic attributed to unintended behavior. Memory leaks were the most common finding by project.
- **RQ3 · Integration barriers.** Dependencies or environment were the most common baseline barrier (**86/266**). Among baseline passers, build configuration was the most common identified barrier for each sanitizer (**8/102** each).
- **RQ4 · Configuration improvements.** **Three of four** local changes restored complete test execution in all three fresh trials. One barrier persisted, and the fifth case's original barrier did not recur. Hatari passed all 98 intended tests in every modified trial after we reduced build parallelism.

## Validation still open

RQ1–RQ3 have cohort results from AI-assisted evidence reviews. Human validation will start with uncertain CI labels, ambiguous diagnostics, and barrier labels where reviewers initially disagreed. The findings apply to the selected projects and their existing suites in one build environment.

One intervention revealed an instrumentation check that misclassified assembly commands as C compilation. We corrected the check for that case and still need to recheck affected cohort runs. RQ4 has local before-and-after evidence. The next step is to test the successful changes in CI and record full suite completion separately from clean passes.

## AI Disclosure

GPT-6.2 Sol wrote this README.
