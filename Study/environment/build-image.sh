#!/usr/bin/env bash
set -euo pipefail

environment=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base=local/cois3060-study:1
image=local/cois3060-study:2

if [[ ${1:-} == --commit-running && $# == 2 ]]; then
    builder=$2
else
    if (( $# != 0 )); then
        echo "Usage: $0 [--commit-running BUILDER]" >&2
        exit 2
    fi
    builder="cois3060-image-builder-$$"
    container run --detach --name "$builder" --cpus 3 --memory 4g \
        --entrypoint /bin/sleep \
        --mount "type=bind,source=$environment,target=/study-environment,readonly" \
        "$base" infinity
    trap 'container delete --force "$builder" >/dev/null' EXIT
    container exec "$builder" /bin/bash -ec '
        export DEBIAN_FRONTEND=noninteractive
        mapfile -t packages < <(sed -nE "/^[a-z0-9]/p" /study-environment/apt-packages.txt | sort -u)
        apt-get update
        apt-get install --yes --no-install-recommends --no-remove "${packages[@]}"
    '
fi

container exec "$builder" /bin/bash -ec '
    while IFS= read -r package; do
        dpkg-query -s "$package" | grep -q "^Status: install ok installed$"
    done < <(sed -nE "/^[a-z0-9]/p" /study-environment/apt-packages.txt | sort -u)
    apt-get clean
    rm -rf /var/lib/apt/lists/*
'

# Debian's systemd package adds journal ACLs that this runtime cannot encode
# in an image layer. The study does not launch journald in its workers.
container exec -i "$builder" python3 - <<'PY'
import os
from pathlib import Path

journal = Path("/var/log/journal")
if journal.is_dir():
    for attribute in os.listxattr(journal):
        if attribute in {"system.posix_acl_access", "system.posix_acl_default"}:
            os.removexattr(journal, attribute)
PY

container exec "$builder" dpkg-query -W '-f=${binary:Package}\t${Version}\n' \
    | LC_ALL=C sort > "$environment/study-packages.tsv.next"
container commit "$builder" "$image"

python3 - "$base" "$image" "$environment" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import sys

base, image = sys.argv[1:3]
environment = Path(sys.argv[3])


def inspect(reference):
    return json.loads(subprocess.check_output(["container", "image", "inspect", reference]))[0]


details = inspect(image)
descriptor = details["configuration"]["descriptor"]
variant = details["variants"][0]
packages = (environment / "study-packages.tsv.next").read_bytes()
versions = dict(line.split("\t", 1) for line in packages.decode().splitlines())
metadata = {
    "image_reference": image,
    "image_index_digest": descriptor["digest"],
    "image_manifest_digest": variant["digest"],
    "image_size_bytes": variant["size"],
    "base_image": base,
    "base_image_digest": inspect(base)["configuration"]["descriptor"]["digest"],
    "committed_at_utc": details["configuration"]["creationDate"],
    "platform": f"{variant['platform']['os']}/{variant['platform']['architecture']}",
    "toolchain": {
        package: versions[package]
        for package in ("clang-23", "llvm-23", "libclang-rt-23-dev", "cmake", "ninja-build", "git", "python3")
    },
    "package_inventory": "study-packages.tsv",
    "package_count": len(versions),
    "package_inventory_sha256": hashlib.sha256(packages).hexdigest(),
    "apt_packages_sha256": hashlib.sha256((environment / "apt-packages.txt").read_bytes()).hexdigest(),
    "network_policy": "default guest networking",
    "guest_user": variant["config"]["config"]["User"],
}
(environment / "study-packages.tsv.next").replace(environment / "study-packages.tsv")
temporary = environment / "study-image.json.next"
temporary.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
temporary.replace(environment / "study-image.json")
PY
