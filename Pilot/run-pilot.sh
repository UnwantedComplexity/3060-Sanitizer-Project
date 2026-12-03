#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 || $# -gt 4 || ( $# -eq 4 && $4 != --confirm-asan ) ]]; then
    echo "Usage: $0 <cjson|zlib|libexpat|pcre2|libuv> <checkout> <new output directory> [--confirm-asan]" >&2
    exit 2
fi

project=$1
checkout=$(realpath "$2")
output=$(realpath -m "$3")
source_dir=$checkout
case "$project" in
    cjson)
        expected_commit=6d9f2443ab071f86e5d9b43025a40929ec41c46c
        project_options=(-DENABLE_CJSON_TEST=ON -DENABLE_CJSON_UTILS=ON -DENABLE_SANITIZERS=OFF
                         -DENABLE_VALGRIND=OFF -DENABLE_SAFE_STACK=OFF)
        ;;
    zlib)
        expected_commit=99623ef7097352da7993ba614161fd6a311e046e
        project_options=(-DZLIB_BUILD_TESTING=ON)
        ;;
    libexpat)
        expected_commit=9421bdd458a0620a3fdab5ee821e890412b42445
        source_dir="$checkout/expat"
        project_options=(-DEXPAT_BUILD_TESTS=ON -DEXPAT_BUILD_DOCS=OFF)
        ;;
    pcre2)
        expected_commit=3a0e7c4c47603294d17974759f9d497ea90274c3
        project_options=(-DPCRE2_BUILD_TESTS=ON -DPCRE2_SUPPORT_JIT=OFF)
        ;;
    libuv)
        expected_commit=ac325226bd37e9ca978694dd01b7cf600f05a339
        project_options=(-DBUILD_TESTING=ON -DLIBUV_BUILD_TESTS=ON -DLIBUV_BUILD_BENCH=OFF
                         -DASAN=OFF -DUBSAN=OFF)
        ;;
    *)
        echo "Unknown pilot project: $project" >&2
        exit 2
        ;;
esac

if [[ $(git -C "$checkout" rev-parse HEAD) != "$expected_commit" ||
      -n $(git -C "$checkout" status --porcelain) ]]; then
    echo "An unmodified checkout of $expected_commit is required." >&2
    exit 2
fi

mkdir "$output"
evidence="$output/evidence"
mkdir "$evidence"
export LC_ALL=C TZ=UTC
export PATH="/usr/lib/llvm-23/bin:$PATH"
unset ASAN_OPTIONS LSAN_OPTIONS UBSAN_OPTIONS

{
    date -u --iso-8601=seconds
    cat /etc/os-release
    uname -smr
    clang-23 --version
    cmake --version
    ctest --version
    ninja --version
    dpkg-query -W clang-23 llvm-23 libclang-rt-23-dev cmake ninja-build git libc6 binutils
    git -C "$checkout" remote get-url origin
    printf 'Commit: %s\n' "$expected_commit"
    git -C "$checkout" submodule status
} > "$evidence/environment.txt"

printf 'mode\tphase\trun\texit_code\twait_seconds\n' > "$evidence/status.tsv"

record_status() {
    local mode=$1 phase=$2 run=$3 status=$4 elapsed=$5
    printf '%s\t%s\t%s\t%s\t%s\n' "$mode" "$phase" "$run" "$status" "$elapsed" >> "$evidence/status.tsv"
    printf '%s %s %s exit=%s (%ss)\n' "$mode" "$phase" "$run" "$status" "$elapsed"
    return "$status"
}

record() {
    local mode=$1 phase=$2 run=$3
    shift 3
    local log="$evidence/$mode-$phase-$run.log"
    local start=$SECONDS status=0
    {
        printf '$'
        printf ' %q' "$@"
        printf '\n'
        "$@" || status=$?
    } > "$log" 2>&1
    record_status "$mode" "$phase" "$run" "$status" "$((SECONDS-start))"
}

record_inventory() {
    local mode=$1 dir=$2 start=$SECONDS status=0 listing parse_error=''
    listing=$(ctest --test-dir "$dir" --show-only=json-v1 2>&1) || status=$?
    if (( status == 0 )); then
        parse_error=$(
            printf '%s\n' "$listing" | python3 -c '
import json
from pathlib import Path
import sys

text = sys.stdin.read()
# PCRE2 prints a CTest banner before the JSON object.
start = 0 if text.startswith("{") else text.find("\n{") + 1
try:
    inventory, _ = json.JSONDecoder().raw_decode(text[start:])
except json.JSONDecodeError as error:
    sys.exit(f"Could not parse CTest inventory JSON: {error}")
if inventory.get("kind") != "ctestInfo" or not inventory.get("tests"):
    sys.exit("No CTest tests registered")
Path(sys.argv[1]).write_text(json.dumps(inventory, indent=2) + "\n")
' "$evidence/$mode-inventory.json" 2>&1
        ) || status=$?
    fi
    if (( status != 0 )); then
        {
            printf '$ ctest --test-dir %q --show-only=json-v1\n' "$dir"
            printf '%s\n' "$listing"
            if [[ -n $parse_error ]]; then
                printf '%s\n' "$parse_error"
            fi
        } > "$evidence/$mode-inventory-error.log"
    fi
    record_status "$mode" inventory 1 "$status" "$((SECONDS-start))"
}

run_mode() {
    local mode=$1 repetitions=${2:-3} dir flags attempt run status=0 built=0
    local -a test_env=(env)
    flags='-O1 -g -fno-omit-frame-pointer'
    case $mode in
        baseline) ;;
        asan)
            flags+=' -fsanitize=address'
            test_env+=(ASAN_OPTIONS=detect_leaks=1:halt_on_error=1)
            ;;
        ubsan)
            flags+=' -fsanitize=undefined -fno-sanitize-recover=undefined'
            test_env+=(UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1)
            ;;
    esac

    for attempt in 1 2 3; do
        dir="$output/$mode"
        if [[ $attempt != 1 ]]; then
            dir="$output/$mode-retry-$attempt"
        fi
        record "$mode" configure "$attempt" env CXX=/usr/bin/clang++-23 "CXXFLAGS=$flags" \
            cmake -S "$source_dir" -B "$dir" -G Ninja \
            -DCMAKE_C_COMPILER=/usr/bin/clang-23 -DCMAKE_BUILD_TYPE=Debug \
            -DCMAKE_EXPORT_COMPILE_COMMANDS=OFF "-DCMAKE_C_FLAGS=$flags" \
            "${project_options[@]}" || continue
        record "$mode" build "$attempt" cmake --build "$dir" --parallel 4 --verbose || continue
        built=1
        break
    done
    (( built )) || return 1
    record_inventory "$mode" "$dir" || return 1
    for ((run = 1; run <= repetitions; run++)); do
        record "$mode" test "$run" "${test_env[@]}" ctest --test-dir "$dir" \
            --parallel 1 --timeout 120 --no-tests=error --verbose \
            --output-junit "$evidence/$mode-$run.xml" || status=1
    done
    return "$status"
}

trap 'git -C "$checkout" status --porcelain > "$evidence/source-status.txt"' EXIT
if [[ ${4:-} == --confirm-asan ]]; then
    run_mode asan 1
    exit
fi
run_mode baseline || exit 1
result=0
run_mode asan || result=1
run_mode ubsan || result=1
exit "$result"
