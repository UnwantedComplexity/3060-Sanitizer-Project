# Repository Population and Sample Size

**Data collected:** November 11, 2026 (Eastern Time)

## Results

The GitHub API census identified 855 candidate repositories matching the study's CMake/CTest focus and the additional language, popularity, activity, and GitHub Actions criteria below. With 95% confidence, a margin of error of ±5 percentage points, and an assumed proportion of 50%, this gives a planning sample of 266 repositories.

| Successive selection criteria | Repositories | Calculated sample size |
| --- | ---: | ---: |
| Public, non-fork, unarchived C repositories; over 100 stars; pushed since May 11, 2026 | 6,586 | 364 |
| Also have a parseable GitHub Actions workflow definition | 3,963 | 351 |
| Also contain CMake build or test configuration | 1,794 | 317 |
| Also contain CTest configuration or test declarations | **855** | **266** |

## Query and Screening

The initial repository search was:

```text
language:C stars:>100 pushed:>=2026-05-11 is:public fork:false archived:false
```

“C” means GitHub's primary-language classification, which was confirmed in the returned metadata. “Over 100 stars” means at least 101. The six-month cutoff uses May 11, 2026; GitHub's `pushed` filter reflects activity on any branch. Forks and archived repositories were excluded to reduce duplication and focus on maintained projects. [GitHub repository search documentation](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories).

GitHub cannot directly filter repository searches by CMake or GitHub Actions configuration. The search was therefore divided into 12 non-overlapping star ranges to retrieve every candidate despite the 1,000-result limit per search. All 6,586 repositories were retrieved without duplicates, and every range matched its reported count. [GitHub Search API documentation](https://docs.github.com/en/rest/search/search).

Files were inspected at recorded default-branch commits. GitHub Actions configuration was identified by a YAML file in `.github/workflows` that parsed with an `on` key and nonempty jobs. There were 3,965 repositories with workflow files, of which two had only malformed or incomplete definitions. This is a configuration measure, not proof of active build/test CI or recent successful runs.

CMake screening covered root and nested `CMakeLists.txt` files, including test harnesses. CTest indicators were uncommented `enable_testing(...)`, `include(CTest)`, or `add_test(...)` declarations in CMake files. Common vendor, dependency, documentation, and example directories were excluded using recorded path rules. Among the final 855 candidates, 180 have their CMake configuration below the repository root, making nested inspection necessary.

These file checks remain screening heuristics. Manual qualification must still establish that the relevant configuration belongs to the project, that its workflows perform build/test CI, that it has discoverable CTest tests, and that it meets the proposed Linux and infrastructure requirements.

## Sample Size Calculation

The conventional proportion calculation uses \(z=1.96\), \(p=0.50\), and \(e=0.05\):

\[
n_0 = \frac{z^2p(1-p)}{e^2}
    = \frac{1.96^2(0.5)(0.5)}{0.05^2}
    = 384.16.
\]

The 50% assumption maximizes the variance and gives a conservative planning value. Applying the finite-population correction to \(N=855\):

\[
n = \frac{Nn_0}{N+n_0-1}
  = \frac{855(384.16)}{855+384.16-1}
  = 265.2782.
\]

Rounding upward gives 266 repositories. Without a finite-population correction, the corresponding target would be 385. This calculation uses a normal approximation and assumes simple random sampling without replacement. [Penn State: Sample Size Needed for Estimating Proportion](https://online.stat.psu.edu/stat506/Lesson02).

## Implications for the Study

A defensible revised target is 266 in-scope repositories, selected randomly from the screened list after qualification. The final eligible population may be smaller than 855; using the candidate count provides a conservative sample-size target for the eligible subset within this list. If qualification leaves fewer than 266 repositories, the study could examine all of them.

The earlier purposive selection of 20–30 projects would need to change to probability sampling. Pilot projects selected for convenience should not displace randomly selected repositories. Build failures after admission will remain study outcomes rather than reasons to replace projects.

The 95%/±5-point target concerns an overall repository proportion. It does not establish the same precision for the smaller baseline-passing subset, individual failure categories, or the 3–5 intervention cases, and it does not correct errors in the screening criteria.
