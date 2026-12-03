#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! $1 =~ ^[0-9]+$ ]]; then
    echo "Usage: $0 <LLVM major version>" >&2
    exit 1
fi

version="$1"

if (( EUID != 0 )); then
    echo "This script must be run as root." >&2
    exit 1
fi

source /etc/os-release

if [[ "$ID" != "debian" ]]; then
    echo "This script requires Debian." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

apt-get update

# Essential LLVM components. Installation fails if any are unavailable.

required=(
    # Compiler and development utilities
    "clang-${version}"
    "clang-tools-${version}"
    "clang-format-${version}"
    "clang-tidy-${version}"
    "clangd-${version}"

    # LLVM tools and libraries
    "llvm-${version}"
    "llvm-${version}-runtime"
    "llvm-${version}-tools"
    "llvm-${version}-linker-tools"

    # Linker and debugger
    "lld-${version}"
    "lldb-${version}"

    # Compiler runtimes and instrumentation
    "libclang-rt-${version}-dev"
    "libfuzzer-${version}-dev"
    "libunwind-${version}-dev"
)

# Validate essential packages before installing anything.

missing=()

for package in "${required[@]}"; do
    if ! apt-cache show "$package" >/dev/null 2>&1; then
        missing+=("$package")
    fi
done

if (( ${#missing[@]} > 0 )); then
    printf 'Required packages are unavailable:\n' >&2
    printf '  %s\n' "${missing[@]}" >&2
    exit 1
fi

# Select optional packages that exist in the configured repositories.

selected=()

for package in "${additional[@]}"; do
    if apt-cache show "$package" >/dev/null 2>&1; then
        selected+=("$package")
    else
        printf 'Skipping unavailable package: %s\n' "$package" >&2
    fi
done

# Install the complete toolchain in one transaction.

apt-get install -y --no-install-recommends \
    "${required[@]}" \
    "${selected[@]}"

echo
echo "LLVM ${version} installation complete."
echo

"clang-${version}" --version
"lldb-${version}" --version
