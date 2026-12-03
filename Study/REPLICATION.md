# Replication package

`Replication.zip` extracts into the project layout, with `Study/` beside the [methodology](../Data%20and%20Methodology.md), [proposal](../Project%20Proposal.md), [population and sample-size memo](../Repository%20Population%20and%20Sample%20Size.md), and [frozen screened frame](../population-analysis/cmake-ctest-frame.csv). It contains the 266 admitted repository records and their retained evidence, the frozen intervention selection and final trials, the direct CMake/CTest validation, and the code and inputs used to produce the reports.

## Verify the evidence and regenerate the reports

Use Python 3.11 or newer. From the extracted `Study/` directory, point the verifier to the original ZIP:

```sh
python3 -B tools/replication.py verify --archive /path/to/Replication.zip
```

The verifier checks ZIP entry integrity and scope in a temporary extraction, verifies the frozen frame, draw queue, and eligibility ledger against their recorded checksums, and checks references to packaged evidence. It runs the packaged report commands and unit tests in that extraction and compares the regenerated files with the saved tables and reports. Verification does not start the experiment runner or require the OCI image, repository checkouts, a GitHub token, or network access.

To regenerate the reports in the working extraction:

```sh
python3 -B study.py barriers
python3 -B study.py intervention-report
python3 -B study.py report
python3 -B -m unittest discover -s tests
```

The [repository table](report/repositories.csv) links each cohort record to the pinned manifest and result. Paths to CMake and CTest artifacts within each result are relative to that result's directory. The [RQ2 review packet](report/RQ2-REVIEW-PACKET.md) explains how to match a group signature to an original log. The [direct comparison](report/validation.md) documents the independently executed CMake/CTest commands used for technical validation.

To rebuild the evidence ZIP from a completed study tree, run `python3 -B Study/tools/replication.py build` from the project root. The default output is `Study/replication/Replication.zip`.

## Retrieve pinned source and recreate the environment

The source checkouts are retrieved by exact commit from the [pinned manifests](inputs/eligibility-ledger.csv). A source citation under `.cache/checkouts/<key>/` uses the source tree for that key. For example, this retrieves the pinned OpenBLAS and bdwgc trees into the extracted study's cache:

```sh
python3 -B tools/replication.py fetch 0120-OpenMathLib--OpenBLAS 0270-bdwgc--bdwgc
```

The fetch command uses the study's checkout helper and verifies the detached commit. The guest runner initializes the recorded submodules and dependencies during a fresh run. Upstream Git or dependency availability can change. Recorded outputs remain available in the ZIP if a source or dependency can no longer be fetched.

`Study-Image.oci.tar` is the separate optional OCI image for rerunning experiments. Verify its index and Linux ARM64 image manifest, configuration, and layer digests against the [pinned environment record](environment/study-image.json). On the study's Apple `container` runtime, load the image using its recorded local reference:

```sh
python3 -B tools/replication.py verify-image --image /path/to/Study-Image.oci.tar
container image load --input /path/to/Study-Image.oci.tar
container image inspect local/cois3060-study:2
```

The study controller checks the imported image index digest before launching an experimental guest. Use a new output directory for fresh cohort runs so the saved evidence stays available for verification.

```sh
python3 -B study.py run --keys 0120-OpenMathLib--OpenBLAS --results replication/independent-results
```

The [frozen intervention protocol](inputs/rq4-protocol.md) and [case list](inputs/rq4-cases.json) identify the comparisons and trial counts. The intervention runner reuses completed records at its fixed output path. In a separate extraction, move `results/interventions` aside before rerunning its `before` and `after` commands. Keep the cohort results in place because their baseline inventories serve as references for the new comparisons.
