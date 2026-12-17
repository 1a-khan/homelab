#!/usr/bin/env bash
# Output is redacted. Raw backups and private evidence are never scanned into CI.
set -euo pipefail
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"
scanner="${repo_root}/tools/bin/gitleaks"
if [[ ! -x "${scanner}" ]]; then
  echo "Run bash scripts/security-install-gitleaks.sh first." >&2
  exit 1
fi
case "${1:---staged}" in
  --staged)
    # Refuse known private artifact paths even if their contents evade detection.
    while IFS= read -r -d '' path; do
      case "${path}" in
        AGENTS.md|docs/*|n8n/*|scripts/*|ansible/*|\
        backups/*|maintenance-reports/*|security-reports/*|.secrets/*|secrets/*|private/*|\
        .env|*/.env|.env.*|*/.env.*|kubeconfig|*/kubeconfig|*.kubeconfig|\
        ansible/*.ini|ansible/group_vars/*.yml|ansible/host_vars/*|\
        *.tfstate|*.tfstate.*|*.tfplan|*/tfplan*|tfplan*|*.tfvars|*.tfvars.json|\
        *.pem|*.key|*.p12|*.pfx|*.dump|*.sql|*.sql.gz|*.snapshot|\
        *.credentials.json|id_rsa*|*/id_rsa*|id_ed25519*|*/id_ed25519*|\
        .vault-token|*/.vault-token|.bao-token|*/.bao-token)
          case "${path}" in scripts/security-check-public-repo.sh|scripts/security-install-gitleaks.sh|.env.example|*/.env.example|.env.*.example|*/.env.*.example|ansible/inventory.example.ini|ansible/group_vars/*.example.yml) continue ;; esac
          echo "Refusing staged private-artifact path: ${path}" >&2
          exit 1 ;;
      esac
    done < <(git diff --cached --name-only --diff-filter=ACMR -z)
    git diff --cached --check
    # Scan added lines; deleted historical values need not block their removal.
    git diff --cached --no-ext-diff --unified=0 --text --diff-filter=ACMR \
      | awk '/^\+[^+]/ { print substr($0, 2) }' \
      | "${scanner}" stdin --redact --no-banner
    ;;
  --history)
    "${scanner}" git --redact --no-banner --log-opts=--all "${repo_root}"
    ;;
  *) echo "Usage: $0 [--staged|--history]" >&2; exit 2 ;;
esac
