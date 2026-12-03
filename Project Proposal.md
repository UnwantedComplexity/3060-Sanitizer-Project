# Does the Test Suite Survive? Measuring and Improving Sanitizer Integration in Open-Source C Projects
 
**Team:** Paul Olteanu, Isaiah Guzman, Jashua Omoit, Eunice Oladele  

## 1. Project Idea and Scope

**Problem.** Automated test suites are a central part of continuous integration (CI), but ordinary test results may not expose memory errors or undefined behavior in C programs. AddressSanitizer (ASan) and UndefinedBehaviorSanitizer (UBSan) can detect several such defects during execution [1, 7]. Adding these checks to a project's testing process may uncover previously unreported problems, but doing so can also expose build incompatibilities, unstable tests, and CI configuration difficulties. The frequency and practical consequences of these issues are worth measuring.

**Proposed solution.** We will develop a tool that builds and tests open-source C projects in a controlled environment, repeats their existing tests under ASan and UBSan, and records differences from an unsanitized baseline. It will inspect GitHub Actions configurations to identify existing sanitizer checks, classify observed failures, and produce actionable reports. For a small subset of projects, we will test whether modest build or CI configuration changes make sanitizer testing reproducible.

**Scope.** The study will examine approximately 20–30 public GitHub repositories written primarily in C, using CMake/CTest, with at least one automated test and a GitHub Actions workflow. Experiments will use one pinned Linux container environment and Clang toolchain. Only ASan and UBSan will be evaluated. Projects requiring specialized hardware, credentials, interactive services, or substantial custom infrastructure will be excluded, with reasons recorded. The project will not develop new sanitizers, introduce fuzzing, assess other operating systems, or attempt comprehensive application-level bug repair.

**Expected outcome.** Deliverables will include an exploratory measurement of sanitizer use and test outcomes, a classification of failures and adoption barriers, a small CI-improvement experiment, a reproducible dataset, and an analysis tool. Results will apply to the selected sample; a passing sanitizer run will not be treated as proof of program correctness.

**Deployment.** The tool will be a command-line application that accepts a repository URL and commit, executes controlled Docker-based builds, and exports a machine-readable record and a Markdown report. A reusable GitHub Actions workflow is a stretch goal.

## 2. Extended Review of Existing Work

Serebryany *et al.* introduced AddressSanitizer as a practical compiler-instrumented detector of memory-access errors [1]. Clang also provides UndefinedBehaviorSanitizer, which instruments selected operations to detect undefined behavior during execution [7]. These tools establish the technical basis for the experiment, but neither determines whether an arbitrary project's existing test suite can use them reliably.

Research on CI provides methods for studying repository practices. Vasilescu *et al.* examined quality and productivity outcomes associated with CI adoption in GitHub projects [2]. Beller *et al.* developed TravisTorrent to support empirical analysis of CI builds and their repository context [3]. Angermeir *et al.* investigated security automation in enterprise-driven open-source CI pipelines, finding that only 6.83% of their studied projects used automated security activities in CI [4]. Their result concerns a broader set of security tools and a different project population; it is not a sanitizer-adoption estimate.

Related tools and studies also address instrumented testing at scale. OSS-Fuzz combines fuzzing engines with sanitizers for continuous testing of open-source software [6]. Nourry *et al.* studied more than a million OSS-Fuzz build logs and developed a taxonomy of fuzzing build failures [5]. These demonstrate both the value of automated dynamic testing and the maintenance problems associated with instrumented builds. Their primary focus is fuzzing infrastructure rather than a project's existing CTest suite.

**Research gap and distinction.** The proposed study examines the *incremental effect of enabling ASan and UBSan on an existing, conventionally passing C test suite*. It will connect three observations in a reproducible workflow: whether sanitizer jobs are configured in GitHub Actions, what changes when existing tests are instrumented, and whether selected integration obstacles can be resolved with modest CI changes. We do not claim that sanitizer adoption or build-failure classification is unexplored; the contribution is a focused evaluation of this intervention in a defined population of C projects.

## 3. Research Questions

1. **RQ1 — Adoption:** Among the sampled repositories, how frequently are ASan or UBSan checks configured in GitHub Actions?
2. **RQ2 — Detection:** Among projects whose baseline tests pass, what proportion produces reproducible new sanitizer diagnostics, and what types of defects do those diagnostics indicate?
3. **RQ3 — Integration barriers:** What build, test, dependency, or environment problems prevent successful sanitizer execution, and how frequently does each category occur?
4. **RQ4 — Process improvement:** For 3–5 selected projects, can small build or CI configuration changes enable reliable sanitizer checks without changing the intended test behavior?

## 4. Data and Method

**Selection and collection.** Candidate repositories will be identified through GitHub's public API and checked against documented inclusion criteria: predominantly C source, CMake-based build, CTest-discoverable tests, a GitHub Actions workflow, and a feasible Linux build. We will select 20–30 eligible repositories across project-size and activity ranges, retain exact commit identifiers, and record screening exclusions. Data will consist of repository metadata, CMake files, workflow definitions, build/test logs, sanitizer reports, and execution times. All data are obtainable from public repositories and experiments conducted by the team.

**Experimental procedure.** Each repository will be built with the same pinned Clang release and dependencies in an isolated, resource-limited Linux container. We will first compile and execute its test suite without sanitizers. Separate ASan and UBSan builds will then execute the same tests under comparable settings. Baseline builds and reported failures will be rerun to distinguish reproducible outcomes from transient failures. CI configurations and invoked scripts will be inspected to verify sanitizer usage rather than relying solely on keyword matches. Baseline build failures and untestable projects will be reported separately from sanitizer-detected defects.

**Analysis and evaluation.** We will report descriptive counts and proportions for configured sanitizer usage, baseline success, successful instrumented builds, and reproducible sanitizer findings. Two team members will independently review diagnostic reports and classify failures (for example, memory-safety finding, undefined behavior, build/link incompatibility, dependency problem, or unstable test), resolving disagreements by discussion. For 3–5 projects, we will prepare minimal configuration or workflow modifications, rerun the same checks, and record which integrations succeed, the changes required, and their execution-time cost. Application defects that remain after successful integration will be documented rather than silently suppressed. Where appropriate, the proposed changes can be demonstrated on forks without requiring upstream acceptance.

**Validity and feasibility.** The sample will be purposive rather than statistically representative. Findings will depend on the selected compiler, platform, test coverage, and repository versions. Sanitizers only report defects reached by executed tests, and instrumentation can change program behavior. Repeated runs, pinned environments, manual classification, and published exclusion criteria will reduce—but not eliminate—these limitations. A five-repository pilot will establish the execution procedure before the sample is expanded.

## 5. Team Members and Responsibilities

All members will participate in literature review, implementation, and evaluation. Each principal activity will have a designated lead.

| Team member | Leading activity | Primary responsibilities |
| --- | --- | --- |
| Isaiah | Literature review and research design | Related work, research questions, inclusion criteria, validity analysis |
| Eunice | Repository selection and data collection | GitHub sampling, CI inspection, metadata and log collection |
| Paul | Tool implementation | Container runner, CMake/CTest integration, sanitizer execution, reporting |
| Jashua | Evaluation and intervention | Failure classification, reproducibility checks, CI changes, analysis |

## 6. Tentative Timeline

| Period | Activity | Lead / participants |
| --- | --- | --- |
| Weeks 4–5 | Extended literature review; finalize questions and sampling criteria | Isaiah / all |
| Weeks 6–7 | Select repositories; conduct five-project pilot; refine classification scheme | Eunice / all |
| Weeks 8–9 | Implement and stabilize the CLI; collect baseline and sanitizer runs | Paul / all |
| Weeks 10–11 | Classify results; test 3–5 CI improvements; repeat affected experiments | Jashua / all |
| Week 12 | Analyze findings, limitations, and reproducibility; finalize tool and dataset | All |
| Exam period | Submit final report; demonstrate tool; deliver presentation | All |

## References

[1] K. Serebryany, D. Bruening, A. Potapenko, and D. Vyukov. “AddressSanitizer: A Fast Address Sanity Checker.” *2012 USENIX Annual Technical Conference*, pp. 309–318, 2012. <https://www.usenix.org/conference/atc12/technical-sessions/presentation/serebryany>

[2] B. Vasilescu, Y. Yu, H. Wang, P. Devanbu, and V. Filkov. “Quality and Productivity Outcomes Relating to Continuous Integration in GitHub.” *Proceedings of ESEC/FSE*, pp. 805–816, 2015. <https://doi.org/10.1145/2786805.2786850>

[3] M. Beller, G. Gousios, and A. Zaidman. “TravisTorrent: Synthesizing Travis CI and GitHub for Full-Stack Research on Continuous Integration.” *Proceedings of MSR*, 2017. <https://doi.org/10.1109/MSR.2017.24>

[4] F. Angermeir, M. Voggenreiter, F. Moyón, and D. Méndez. “Enterprise-Driven Open Source Software: A Case Study on Security Automation.” *Proceedings of ICSE—Software Engineering in Practice*, 2021. <https://doi.org/10.1109/ICSE-SEIP52600.2021.00037>

[5] O. Nourry, Y. Kashiwa, W. Shang, H. Shu, and Y. Kamei. “My Fuzzers Won’t Build: An Empirical Study of Fuzzing Build Failures.” *ACM Transactions on Software Engineering and Methodology*, 34(2), article 29, 2025. <https://doi.org/10.1145/3688842>

[6] Google. “OSS-Fuzz: Continuous Fuzzing for Open-Source Software.” Project documentation. <https://github.com/google/oss-fuzz>

[7] LLVM Project. “AddressSanitizer” and “UndefinedBehaviorSanitizer.” Clang documentation. <https://clang.llvm.org/docs/AddressSanitizer.html>; <https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html>
