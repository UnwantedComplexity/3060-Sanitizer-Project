# Does the Test Suite Survive? Measuring and Improving Sanitizer Integration in Open-Source C Projects

**COIS-3060H · Software Processes**  
**Team** · Paul Olteanu, Isaiah Guzman, Jashua Omoit, Eunice Oladele

## Abstract

We studied how open-source C projects configure sanitizer testing, what their existing test suites reveal under instrumentation, and what prevents those suites from running. Among 266 GitHub repositories, 90 (33.8%) configured AddressSanitizer (ASan), UndefinedBehaviorSanitizer (UBSan), or both for ordinary tests. Among the 102 repositories whose baseline suites passed consistently, 34 produced a reproducible diagnostic attributed to unintended behavior. Dependencies and environment were the most frequent baseline barriers. Local build configuration changes enabled repeatable instrumented testing in three of the five cases selected for intervention.

## Methodology

**Sampling.** A GitHub API search on November 11, 2026 returned 6,586 public, unarchived, non-fork repositories whose primary language was C, with over 100 stars and a push since May 11. File screening for GitHub Actions and CMake/CTest yielded 855 candidates. A finite-population calculation using a nominal 95% confidence level, a five-percentage-point margin of error, and an assumed proportion of 50% gave a planning target of 266. We screened candidates in seeded random order at pinned commits, requiring project-owned CMake/CTest tests, GitHub Actions build or test activity, and a documented Linux path. We reached 266 eligible repositories at draw rank 334 after excluding 67 candidates. One unavailable candidate remained unclassified. [Population and sample-size analysis](Repository%20Population%20and%20Sample%20Size.md)

**CI inspection and test runs.** We traced workflows, build settings, and invoked scripts to classify ASan and UBSan separately. A configured check linked an instrumented build to an ordinary unit, integration, or smoke test. We excluded standalone fuzzing and build-only checks. The UBSan measure required enabling the `undefined` group. A Python command-line tool ran isolated builds with Clang 23, CMake, and Ninja in pinned Debian ARM64 guests. Each project served as its own control. After three complete baseline passes, the tool attempted separate ASan and UBSan builds and repeated available suites three times with test state reset. It checked compile and link flags, CTest inventories, and recorded dependency revisions. ASan included leak detection, and UBSan ran with recovery disabled. [Clang ASan documentation](https://clang.llvm.org/docs/AddressSanitizer.html) · [Clang UBSan documentation](https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html)

**Review and confirmation.** A diagnostic counted when a fresh build reproduced a report from any initial run, matching the sanitizer, diagnostic type, test, and source location. Independent AI reviewers examined the logs, test outcomes, and pinned source to attribute diagnostics. The barrier review classified the first evidenced obstacle for each attempted build and test configuration. Reviewers clarified recurring disagreements and recoded affected cases before lead adjudication. Final pre-adjudication agreement was 466/532 CI labels, 903/904 diagnostic groups, and 470/470 barrier decisions. A direct CMake/CTest comparison matched the tool on 45 suite runs across five projects with short, passing suites. [Tool validation](Study/report/validation.md)

**Interventions.** Eleven baseline-passing repositories had a barrier recorded at least twice under the same sanitizer. Before attempting repairs, we used a seeded draw to select five cases spanning build, environment, and test barriers, including a multipart case. Each original configuration ran in three fresh guests. Four cases had a configuration change evaluated in three more guests at the same commit. Integration success required verified instrumentation, the intended inventory, and completion of every test within its time limit. Clean passes were measured separately. [Frozen case list](Study/inputs/rq4-cases.json) · [Trial protocol](Study/inputs/rq4-protocol.md)

## Results

### RQ1 · How often are sanitizer tests configured in CI?

| Sanitizer | Configured | Absent | Uncertain |
| --- | ---: | ---: | ---: |
| ASan | 89 (33.5%) | 171 | 6 |
| UBSan | 76 (28.6%) | 182 | 8 |
| Either | 90 (33.8%) | 170 | 6 |

Approximately one-third of the cohort had a configured sanitizer test path. Resolving all six unknown cases could raise the share for either sanitizer to 36.1%. Tracing the build used by each test found sanitizer flags set in scripts and workflow options that had no effect on the selected build. [Adoption validation](Study/report/RQ1-VALIDATION.md)

### RQ2 · What additional diagnostics do existing suites reveal?

Of 102 repositories with three passing baseline suites, 92 reached verified execution with at least one sanitizer. Fresh builds confirmed a recurring diagnostic in 38 repositories. After attribution, **34/102 (33.3%)** baseline passers had at least one unintended diagnostic. Among the repositories that reached instrumented testing, the share was **34/92 (37.0%)**. LeakSanitizer memory leaks appeared in 19 of the 34 repositories, and UBSan reports of calls through incompatible function pointers appeared in 10. Category counts can overlap.

Review attributed 859 of 904 confirmed diagnostic groups to unintended behavior, 30 to dependencies, and 14 to documented behavior. One group remained unresolved in a repository already counted for other findings. A single repository contributed 676 groups, so repository-level counts provide a clearer measure of how widely findings occurred. [Diagnostic attribution review](Study/report/RQ2-REVIEW-PACKET.md)

### RQ3 · What prevents sanitizer testing?

| First evidenced barrier | Baseline (n = 266) | ASan (n = 102) | UBSan (n = 102) |
| --- | ---: | ---: | ---: |
| Dependencies or environment | 86 (32.3%) | 2 (2.0%) | 2 (2.0%) |
| Build configuration | 46 (17.3%) | 8 (7.8%) | 8 (7.8%) |
| Test discovery or execution | 32 (12.0%) | 2 (2.0%) | 2 (2.0%) |
| Unresolved | 0 | 0 | 1 (1.0%) |

Dependencies and environment dominated baseline failures. Once baseline passed, build configuration was the most frequent identified barrier for both sanitizers. Suite failures explained solely by sanitizer findings occurred in 24 ASan and 28 UBSan configurations and counted as execution outcomes. The same suite passed all three times in 66 ASan and 61 UBSan comparisons. For those suites, we divided each repository's median instrumented time by its median baseline time. The median ratio across repositories was 1.77 for ASan and 1.11 for UBSan. [Barrier analysis and timing](Study/report/RQ3-BARRIERS.md)

### RQ4 · Can small configuration changes make testing reliable?

| Project | Sanitizer | Complete trials, original → modified | Outcome |
| --- | --- | --- | --- |
| OpenBLAS | UBSan | 0/3 → 3/3 | Linking the Fortran test drivers against the UBSan runtime enabled all 124 tests to report outcomes. In every trial, 109 passed and 15 reported UBSan diagnostics. |
| Hatari | ASan | 0/3 → 3/3 | The original builds hit the 900-second limit. Serializing compilation let the builds finish in 124–132 seconds. All 98 tests passed in each modified trial. |
| bdwgc | UBSan | 0/3 → 3/3 | Selecting the shared UBSan runtime resolved a strict shared-library link failure. All 18 tests passed in each modified trial. |
| json-c | UBSan | 0/3 → 0/3 | One allocator-interposition test reached its timeout in every trial, including after the runtime linkage change. |
| SZ3 | UBSan | 3/3 → — | All 90 tests passed in each fresh original trial. The earlier configuration timeout did not recur, so testing ended with the original configuration. |

Three of the four tested changes restored complete execution. OpenBLAS showed why clean passes and integration success are separate measures. Its link fix allowed the full suite to run and surface diagnostics. The case also exposed a verifier error that counted assembly commands as C compilation. The final OpenBLAS trials used a corrected verifier that records assembly separately. The cohort estimates reflect the original verifier. [Before-and-after evidence](Study/report/RQ4-INTERVENTIONS.md)

## Limitations

The estimates describe the accessible, eligible repositories from the screened frame. Popularity and activity thresholds, CMake/CTest eligibility, and the requirement for a stable baseline limit how far the results generalize. The adoption review measured pinned workflow configurations. It inferred execution from visible build-to-test paths, and some action implementations remained opaque.

The experiments used one Debian ARM64 image, one compiler release, and each project's existing tests. Coverage depends on the exercised paths and on which dependencies were instrumented. Dependency matching covers recorded Git revisions, with less visibility into tarballs and other downloads. Three runs can miss intermittent behavior. The intervention results describe five selected cases and their local resource limits.

AI agents performed the independent evidence reviews and reconciliations. Human team validation remains outstanding. The direct command cross-check covered short, passing suites, so its agreement has limited bearing on complex build and test failures.

## Conclusion

Ordinary CTest suites exposed unintended behavior in about one-third of repositories with a stable baseline. Making that testing practical required attention to dependency setup, linking, and build resources as well as compiler flags. The intervention cases show the value of recording instrumented build success, suite completion, and diagnostic outcomes separately when evaluating sanitizer integration.

The replication package contains the pinned manifests, runner, logs, review ledgers, and intervention trials. A clean extraction regenerated the analysis outputs byte-for-byte and passed all nine tool tests. [Replication package](Study/replication/Replication.zip) · [Replication guide](Study/REPLICATION.md)
