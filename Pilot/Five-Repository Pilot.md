# Five-repository sanitizer pilot

**Run dates:** November 23–24, 2026 (Toronto time)

We ran existing CTest suites in the same Debian forky/sid ARM64 VM, `cois3060-debian-pilot`, with four vCPUs and 4 GiB of RAM. The toolchain was Clang/LLVM 23.1.6, CMake/CTest 4.4.5, and Ninja 1.13.2. The five projects were chosen from the screened list to exercise different build and test setups before the main study. [Screened repository list](../population-analysis/cmake-ctest-frame.csv)

## Results

All five repositories built successfully in all three modes. Baseline and UBSan passed in all 15 runs each after correcting the libuv guest setup. ASan passed in 12 of 15 runs. The three ASan failures were all in libuv, where LeakSanitizer reported one documented leak signature in both test runners.

| Repository | CTest entries per run | Baseline suites passed | ASan suites passed | UBSan suites passed |
| --- | ---: | ---: | ---: | ---: |
| cJSON | 22 | 3/3 | 3/3 | 3/3 |
| zlib | 18 | 3/3 | 3/3 | 3/3 |
| Expat | 1 | 3/3 | 3/3 | 3/3 |
| PCRE2 | 3 | 3/3 | 3/3 | 3/3 |
| libuv | 2 | 3/3 | 0/3 | 3/3 |

The table covers 45 comparison runs. The CTest counts refer to registered entries. Expat's single entry reported 5,436 checks per execution. libuv's two entries each listed 545 internal cases, with 11 skips per runner across all modes. Those skips included tests for other platforms, tests that require root, and a test that requires a terminal.

## Experimental setup

Each project used its screened commit and the same project-specific CMake options across modes. Separate build directories used `-O1 -g -fno-omit-frame-pointer`. The ASan mode used `-fsanitize=address` with leak detection enabled, and the UBSan mode used `-fsanitize=undefined -fno-sanitize-recover=undefined`. CTest used a single job and a 120-second timeout per registered test. We ran each mode three times, with successful baseline runs required before the sanitizer comparisons.

| Repository | Commit | CMake setup and workload |
| --- | --- | --- |
| [cJSON](https://github.com/DaveGamble/cJSON/tree/6d9f2443ab071f86e5d9b43025a40929ec41c46c) | `6d9f2443ab071f86e5d9b43025a40929ec41c46c` | Root build with library and utility tests enabled. |
| [zlib](https://github.com/madler/zlib/tree/99623ef7097352da7993ba614161fd6a311e046e) | `99623ef7097352da7993ba614161fd6a311e046e` | Root build with examples, coverage, and package-consumer tests. |
| [Expat](https://github.com/libexpat/libexpat/tree/9421bdd458a0620a3fdab5ee821e890412b42445) | `9421bdd458a0620a3fdab5ee821e890412b42445` | Build from the `expat/` subdirectory with tests enabled and man-page generation disabled. |
| [PCRE2](https://github.com/PCRE2Project/pcre2/tree/3a0e7c4c47603294d17974759f9d497ea90274c3) | `3a0e7c4c47603294d17974759f9d497ea90274c3` | Root build with the default 8-bit library and JIT disabled. |
| [libuv](https://github.com/libuv/libuv/tree/ac325226bd37e9ca978694dd01b7cf600f05a339) | `ac325226bd37e9ca978694dd01b7cf600f05a339` | Root build with shared and static test runners enabled and benchmarks disabled. |

The shared runner preserves verbose CTest output, JUnit reports, JSON test inventories, and verbose build logs with the compiler and linker commands. The cJSON pilot evidence also includes matching fixture hashes and the sanitizer runtime symbols from the built binaries. [cJSON fixture hashes](five-repo-evidence/cjson/source-fixtures.sha256) · [cJSON runtime symbols](five-repo-evidence/cjson/instrumentation-symbols.txt)

## Integration observations

**Machine setup.** In all three original baseline runs, libuv's shared and static runners failed the same IPv6 reverse-lookup test with `UV_EAI_AGAIN`. The guest had an IPv6 loopback interface and lacked an entry for `::1` in `/etc/hosts`. Adding `::1 localhost ip6-localhost ip6-loopback` inside the guest restored local resolution. The failing test then passed using the original executable. This was a baseline environment barrier. We kept the original results and used the same repaired environment for all three modes of the libuv comparison. [Original baseline log](five-repo-evidence/libuv-before-ipv6/baseline-test-1.log) · [Resolver check](five-repo-evidence/libuv-resolver.log)

**Build discovery and dependencies.** Expat locates its CMake project one level below the repository root. PCRE2 configured without optional compression and line-editing libraries, and its test runner consistently skipped cases requiring unavailable build features. cJSON emitted a deprecation warning for its older CMake minimum version while all three configurations completed. [PCRE2 configure log](five-repo-evidence/pcre2/baseline-configure-1.log) · [PCRE2 test log](five-repo-evidence/pcre2/baseline-test-1.log) · [cJSON configure log](five-repo-evidence/cjson/baseline-configure-1.log)

**Project-specific sanitizer settings.** libuv's native CMake ASan option defines a macro that skips its `error_message` subtest. Our comparison enabled ASan through compiler flags and kept the project's default test settings. LeakSanitizer reported a 23-byte allocation from `uv__unknown_err_code` in both runners in every ASan run, including the full suite after a clean rebuild. libuv documents this behavior for unknown error codes. We classified the reports as one documented signature and observed zero unintended sanitizer findings. [ASan test log](five-repo-evidence/libuv/asan-test-1.log) · [Clean rebuild log](five-repo-evidence/libuv-asan-confirmation/asan-test-1.log) · [Native ASan option](https://github.com/libuv/libuv/blob/ac325226bd37e9ca978694dd01b7cf600f05a339/CMakeLists.txt#L67-L78) · [Test guard](https://github.com/libuv/libuv/blob/ac325226bd37e9ca978694dd01b7cf600f05a339/test/test-error.c#L39-L51) · [Error API documentation](https://github.com/libuv/libuv/blob/ac325226bd37e9ca978694dd01b7cf600f05a339/docs/src/errors.rst#L356-L364)

**Result collection.** PCRE2's CTest hook prints a banner before the JSON inventory. We retained one original log as evidence. On reruns, the runner extracts and validates the JSON and saves raw output only when discovery fails. zlib runs nested builds and has a deliberate package-configuration failure marked `WILL_FAIL`. The nested configure commands propagate the sanitizer flags. CTest marks this negative test as a pass when it correctly rejects the requested component. [PCRE2 raw inventory](five-repo-evidence/pcre2/baseline-inventory-1.log) · [zlib inventory](five-repo-evidence/zlib/asan-inventory.json) · [zlib test log](five-repo-evidence/zlib/asan-test-1.log)

**Repeated test state.** Each repetition ran fresh test processes in the build directory for its mode. zlib leaves generated coverage counters in that directory across runs. The main runner should reset generated test state explicitly before each repeat, particularly for tests that write coverage data or execute nested builds.

## Rerun and evidence

All five pinned checkouts are under `/home/pilot/five-repo-pilot/sources` in the VM. One script handles all five repositories. Run this loop from the course workspace, or use a single project name to repeat one comparison. Each run writes its results to a fresh directory. [Shared runner with exact build options](run-pilot.sh)

```sh
vm=cois3060-debian-pilot
pilot_output=$(container exec --user pilot "$vm" \
  mktemp -d /home/pilot/five-repo-pilot/rerun.XXXXXX)

for repo in cjson zlib libexpat pcre2 libuv; do
  pilot_rc=0
  container exec --interactive --user pilot --env HOME=/home/pilot \
    --workdir /home/pilot/five-repo-pilot "$vm" bash -s -- \
    "$repo" "sources/$repo" "$pilot_output/$repo" < Project/Pilot/run-pilot.sh \
    || pilot_rc=$?
  printf '%s exit status: %s\n' "$repo" "$pilot_rc"
done
```

Each repository's `evidence/status.tsv` lists the phase and test outcomes. Libuv's documented leak makes its ASan test runs fail in this configuration. To repeat just the clean-build confirmation, select libuv, supply a fresh output directory, and append `--confirm-asan` before the input redirection.

## VM setup

Apple `container` 1.7.1 ran Linux 6.18.15 from `local/debian-machine:latest` at digest `sha256:7b4c171a70f84c5103b2abbb0995e217a4b2edb6f71ad173b464bd71308541a6`.

```sh
vm=cois3060-debian-pilot-new
container run --detach --name "$vm" --cpus 4 --memory 4G \
  --entrypoint /bin/sleep local/debian-machine:latest infinity
container cp "$HOME/Documents/LLVM-bootstrap.sh" "$vm:/root/LLVM-bootstrap.sh"
container exec "$vm" bash /root/LLVM-bootstrap.sh 23
container exec "$vm" env DEBIAN_FRONTEND=noninteractive apt-get install -y \
  --no-install-recommends cmake ninja-build git libc6-dev binutils python3
container exec "$vm" useradd --create-home --home-dir /home/pilot --shell /bin/bash pilot
container exec "$vm" sh -ec '
  grep -qE "^[[:space:]]*::1[[:space:]]" /etc/hosts ||
    printf "\n::1 localhost ip6-localhost ip6-loopback\n" >> /etc/hosts
'

container exec --interactive --user pilot --env HOME=/home/pilot \
  --workdir /home/pilot "$vm" bash -s <<'SETUP'
set -euo pipefail
mkdir -p five-repo-pilot/sources
cd five-repo-pilot/sources
while read -r repo slug commit; do
  git init -q "$repo"
  git -C "$repo" remote add origin "https://github.com/$slug.git"
  git -C "$repo" fetch --depth=1 origin "$commit"
  git -C "$repo" checkout --detach FETCH_HEAD
done <<'REPOS'
cjson DaveGamble/cJSON 6d9f2443ab071f86e5d9b43025a40929ec41c46c
zlib madler/zlib 99623ef7097352da7993ba614161fd6a311e046e
libexpat libexpat/libexpat 9421bdd458a0620a3fdab5ee821e890412b42445
pcre2 PCRE2Project/pcre2 3a0e7c4c47603294d17974759f9d497ea90274c3
libuv libuv/libuv ac325226bd37e9ca978694dd01b7cf600f05a339
REPOS
SETUP
```
