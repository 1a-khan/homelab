#!/usr/bin/env bash
# Install a pinned official release locally; no sudo or system package changes.
set -euo pipefail
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="8.30.1"
case "$(uname -s)/$(uname -m)" in
  Linux/x86_64) platform="linux_x64" ;;
  Linux/aarch64|Linux/arm64) platform="linux_arm64" ;;
  *) echo "Unsupported platform; install Gitleaks from its official releases." >&2; exit 1 ;;
esac
work_dir="$(mktemp -d)"
trap 'rm -rf "${work_dir}"' EXIT
archive="gitleaks_${version}_${platform}.tar.gz"
base="https://github.com/gitleaks/gitleaks/releases/download/v${version}"
curl --fail --silent --show-error --location "${base}/${archive}" -o "${work_dir}/${archive}"
curl --fail --silent --show-error --location "${base}/gitleaks_${version}_checksums.txt" -o "${work_dir}/checksums.txt"
awk -v name="${archive}" '$2 == name {print; found=1} END {if (!found) exit 1}' \
  "${work_dir}/checksums.txt" > "${work_dir}/selected-checksum.txt"
(cd "${work_dir}" && sha256sum --check selected-checksum.txt)
tar -xzf "${work_dir}/${archive}" -C "${work_dir}" gitleaks
mkdir -p "${repo_root}/tools/bin"
install -m 0755 "${work_dir}/gitleaks" "${repo_root}/tools/bin/gitleaks"
"${repo_root}/tools/bin/gitleaks" version
