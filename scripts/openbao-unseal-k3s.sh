#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
kubeconfig="${repo_root}/kubeconfig"
namespace="openbao"
pod="openbao-0"

if [[ ! -t 0 || ! -t 1 ]]; then
  echo "Run this script in your local interactive terminal for hidden key entry." >&2
  exit 1
fi

for index in 1 2 3; do
  printf "Enter distinct unseal key %s of 3 at OpenBao's hidden prompt.\n" "${index}"
  # Let bao read the key from the terminal; never put key values in argv.
  kubectl --kubeconfig "${kubeconfig}" -n "${namespace}" exec -it "${pod}" -- \
    bao operator unseal
done

kubectl --kubeconfig "${kubeconfig}" -n "${namespace}" exec "${pod}" -- bao status
