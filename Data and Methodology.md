# Does the Test Suite Survive? Measuring and Improving Sanitizer Integration in Open-Source C Projects

**Deliverable 2: Data and Methodology**  
**Team:** Paul Olteanu, Isaiah Guzman, Jashua Omoit, Eunice Oladele

## 1. Research Questions

| Research question | Motivation | Approach | Expected results |
| --- | --- | --- | --- |
| **RQ1 — Adoption:** How frequently are ASan or UBSan test checks configured in the sampled repositories' GitHub Actions workflows? | A project may have ordinary CI without instrumented testing. Configuration evidence establishes the starting point for improvement. | Inspect workflows, matrices, referenced scripts, and build options at each pinned commit, then classify each sanitizer separately. | A sample-level adoption profile, including conditional, non-blocking, and uncertain configurations. |
| **RQ2 — Detection:** Among projects with consistently passing baseline tests, what proportion produces reproducible new sanitizer diagnostics, and what error categories appear? | Passing ordinary tests may conceal memory errors or undefined behavior. | We will compare repeated runs of the same suite with and without each sanitizer. Two reviewers will independently record the error type, source location, affected test, and recurrence using the shared criteria in Sections 4–6. | An estimate within the sample of additional observable findings and their categories. Zero findings would also be meaningful. |
| **RQ3 — Integration barriers:** What build, dependency, environment, or test problems obstruct sanitizer testing, and how frequently do they occur? | Instrumentation can fail before it provides useful evidence about application behavior. | Classify failed phases and inconsistent outcomes; compare each sanitizer arm against its baseline and examine supporting logs. | A practical barrier matrix and requirements for the tool's checks and reports. |
| **RQ4 — Process improvement:** For 3–5 selected projects, can small build or CI configuration changes enable reliable sanitizer checks while preserving the intended tests? | An actionable process improvement must be demonstrably reproducible without hiding defects. | Compare original and modified configurations at the same source commit, repeat both, and measure execution reliability, effort, and cost. | Evidence about which modest interventions work, which remain unsuccessful, and their tradeoffs. |

## 2. Study Design

A pilot for five repositories will reveal integration barriers and refine our collection and classification methods. These findings will guide a command-line tool that accepts a repository URL, commit, and build configuration. The tool will run isolated builds, verify instrumentation and test consistency, and produce JSON/CSV data and a Markdown report.

After the pilot, the environment, analysis rules, and tool version will remain fixed while we evaluate the remaining repositories. Pilot projects will be rerun under the final procedure for the empirical analysis, but kept separate from the tool's independent evaluation.

The full sample will address RQ1–RQ3. For RQ4, we plan to examine three to five cases in depth. Three cases can cover build, environment, and test barriers when all three are observed. A fourth or fifth allows us to examine a case involving multiple parts of the setup or see whether a barrier also occurs in another project. Five cases cap the evaluation at 30 fresh before-and-after sanitizer trials. Section 6 defines how we will select the cases before attempting fixes.

## 3. Data Sources and Collection

The dataset will combine public GitHub repository data with results from our experiments. Our November 11, 2026 API search found 6,586 public C repositories with more than 100 stars and a push since May 11, excluding forks and archived repositories. File screening identified 855 candidates with a GitHub Actions workflow and CMake/CTest indicators. This count gives a planning target of 266 repositories at 95% confidence, ±5 percentage points, and an assumed proportion of 50%. We will use a recorded random seed to order all 855 candidates, then assess them in that order until 266 qualify or the list is exhausted.

We will confirm C as the primary language from GitHub metadata. At each pinned commit, we will check that the CMake targets and tests belong to the project and trace a GitHub Actions job through its steps and scripts to verify that it builds or tests the project. Runner settings, build instructions, and dependency setup will show whether there is a Linux build path and whether tests require specialized hardware, private credentials, or services unavailable in our container. We will record the evidence and reason for each eligibility decision.

The CMake files must identify a project test suite. After CMake configuration succeeds, we will record the test inventory with `ctest --show-only=json-v1`. Projects with verified out-of-scope requirements will be excluded. For projects admitted on the documented build and test setup, failures during configuration, test discovery, or execution will count toward the feasibility analysis.

Existing [OSS-Fuzz](https://google.github.io/oss-fuzz/) data concerns fuzzing workloads rather than ordinary CTest suites. We will therefore generate matched baseline, ASan, and UBSan results ourselves. Collection will capture build logs, test outcomes, sanitizer reports, and execution times, while CTest's JSON test descriptions will support automated comparison.

## 4. Data Processing and Attributes

Each repository at its selected commit will be the main unit of analysis, with repeated runs establishing consistency.

| Data group | Main attributes and purpose |
| --- | --- |
| Repository context | URL, commit, size, and activity describe the sample and identify the version studied. |
| CI configuration | Sanitizer settings, test commands, and workflow conditions establish whether instrumented testing is configured. |
| Experimental conditions | Compiler and dependency versions, build options, and test selection establish comparability. |
| Execution outcomes | Build status, passed/failed/skipped tests, and elapsed time describe feasibility and cost. |
| Diagnostics and changes | Error category, source location, recurrence, and configuration changes support classification and evaluation. |

CI inspection will follow workflows into their build options and scripts. Conditional and failure-tolerant jobs will be distinguished, and unclear cases will remain uncertain. Processing will standardize outcomes and group repeated diagnostics by error category and source location, ignoring incidental differences such as temporary paths. Manual review will check these groupings and distinguish sanitizer findings from build, dependency, environment, and ordinary test failures. [Nourry et al.'s](https://posl.ait.kyushu-u.ac.jp/~kamei/publications/Nourry_TOSEM2024.pdf) build-failure study provides a basis for this classification, which we will adapt to our setting. Missing or skipped results will remain separate from passes.

For each distinct diagnostic, both reviewers will read the original sanitizer output, the CTest result, and the relevant source or test. They will record the sanitizer and error type, test name, first relevant source location, and the runs in which the diagnostic occurred. They will also record whether the evidence points to project code, a test, or a dependency, and whether the test intentionally triggers the reported behavior. Matching requires the same error type and source location with a compatible test and stack context. Missing or ambiguous evidence will be marked uncertain, with a reference to the log or source supporting each decision.

The following hypothetical example illustrates why these distinctions matter:

| Mode | Observed outcome | Interpretation |
| --- | --- | --- |
| Baseline | Full suite passes three times | Ordinary testing provides a stable comparison. |
| ASan | Use-after-free at `parser.c:84` in two of three runs and once after a clean rebuild | A confirmed intermittent diagnostic exposes a problem the baseline did not reveal. |
| UBSan | Linking fails before tests run | An integration barrier prevents any conclusion about runtime behavior. |

## 5. Methodology and Experimental Setup

Each project will act as its own control. Its baseline, ASan, and UBSan variants will use the same commit, dependencies, test inputs, and project options. Builds will run in a versioned Linux container with Clang/LLVM, CMake, and Ninja on a single host. The pilot will establish practical resource and time limits, which will then remain fixed across comparisons.

All variants will use the same optimization and debugging settings (`-O1 -g -fno-omit-frame-pointer`). Separate build directories and inspection of compiler/linker commands will help establish that instrumentation is actually applied.

| Variant | Planned configuration |
| --- | --- |
| Baseline | No sanitizer instrumentation. |
| ASan | `-fsanitize=address` (with leak detection) during compilation and linking. |
| UBSan | `-fsanitize=undefined` with `-fno-sanitize-recover=undefined`, so detected errors produce failing test outcomes. |

The baseline suite will run three times. Projects passing the complete, nonempty suite in every run will proceed to separate ASan and UBSan comparisons, each repeated three times with test state reset. Projects failing this requirement will remain in the feasibility and barrier analysis. Test selection will remain consistent across modes, as missing tests or altered inventories will prevent a clean comparison.

The three initial runs will show how consistently a diagnostic appears. Requiring it in every run would discard findings that recur only intermittently, so RQ2 will count a diagnostic when it matches an initial report in a fresh build and run under the same conditions. We will report the initial frequency separately as consistent (3 of 3) or intermittent (1 or 2 of 3), and retain findings that the fresh run does not confirm. Failed builds will be retried for three total attempts. A crash or timeout without a sanitizer report will remain an unexplained failure. Here, “new” means newly visible relative to the baseline, not necessarily previously unknown to maintainers.

The tool will use Python, Requests for API access, ruamel.yaml for workflow parsing, pandas for analysis, and Matplotlib for figures. Its extraction rules will be deterministic, with manual review of classifications. The five selected projects will support development, while the remaining projects will provide an independent evaluation.

## 6. Evaluation and Validation

| Measure | Purpose and interpretation |
| --- | --- |
| Configured adoption (RQ1) | The proportion of sampled repositories with a verified sanitizer test configuration; uncertain cases will be shown separately. |
| Additional findings (RQ2) | The proportion of baseline-passing repositories with confirmed unintended diagnostics, also reported among those that reached instrumented test execution. |
| Integration barriers (RQ3) | The proportion of attempted repositories affected by each failure category, distinguishing baseline problems from sanitizer-specific obstacles. |
| Reliability | The proportion of baseline-passing repositories also passing the same suite in all three runs under each sanitizer; intermittent outcomes will be reported separately. |
| Execution cost | The ratio of median sanitizer runtime to median baseline runtime for identical suites passing all three runs in both modes. This avoids treating early termination as a speed improvement. |

Two team members will calibrate a shared review guide on the five pilot projects, using examples for adoption, failure categories, and diagnostic matching. They will then review the study records independently and report exact agreement for each type of decision before reconciliation. If agreement for a decision type falls below 80%, or reviewers repeatedly disagree on the same category, the team will clarify the rule and independently recode the affected records. A third team member will adjudicate remaining disagreements. The results will show agreement before and after any recoding and retain unresolved cases as uncertain. Deliberate negative-test diagnostics and uncertain cases will be reported separately from confirmed unintended findings.

Tool correctness will be assessed against manually reviewed logs on the non-pilot repositories. A second member will also repeat five projects using direct CMake/CTest commands to check that the tool preserves their outcomes. Agreement in statuses, test counts, and diagnostic locations will measure reporting accuracy; controlled examples with known outcomes will check error handling.

For RQ4, the case pool will consist of projects with a stable passing baseline and a barrier seen in at least two attempts with the same sanitizer. We will classify the primary barrier as build configuration, dependencies or environment, or test discovery or execution. If both sanitizer configurations qualify, we will choose one at random. Before attempting repairs, we will use a recorded random seed to draw one case involving multiple parts of the setup, such as dependency setup and linking, if available. We will then draw one case from each category still unrepresented and fill remaining places by random draw from the rest of the pool, up to five cases. If fewer projects qualify, we will report the smaller set.

Each case will have the same budget of two person-hours for diagnosis and configuration changes. Changes to build or CI settings will preserve application logic, tests, and sanitizer checks. The original and modified configurations will each undergo three fresh trials at the same source commit. We will compare integration success, remaining failures, effort, and execution cost. Cases that exhaust the budget without a working change will remain in the results as unresolved.

Successful integration will mean that instrumented tests reliably execute and report their outcomes. It can therefore expose an application defect even when the suite does not pass; clean test success will be measured separately. The final CLI, container setup, manifests, and reports will support local use, with selected CI changes demonstrated on team-controlled forks. A teammate will check reproducibility from the supplied materials.

The findings will be limited by the sample size, one platform, existing test coverage, and any uninstrumented dependencies. Three repetitions also cannot eliminate uncertainty about unstable tests. Recorded environments, retained failures, and manual validation will make these limits visible, while our conclusions will describe the selected projects rather than claim general defect rates or program correctness.

## 7. Overview Diagram

```mermaid
flowchart TD
    A["Public GitHub repositories and metadata"] --> B["Sample selection and collection at fixed commits"]
    B --> C["Workflow inspection"]
    C --> R1["RQ1: Configured adoption"]
    B --> D["Five-project exploratory pilot"]
    D --> E["Tool development and fixed study protocol"]
    E --> F["Repeated baseline, ASan, and UBSan experiments"]
    F --> G["Reviewed findings and failure categories"]
    G --> R2["RQ2: Additional diagnostics"]
    G --> R3["RQ3: Integration barriers"]
    G --> H["Configuration changes for 3–5 projects"]
    H --> I["Before/after evaluation"]
    I --> R4["RQ4: Process improvement"]
    F --> J["Tool validation against logs and direct test runs"]
    J --> K["CLI, reproducible dataset, and reports"]
    I --> K
```
