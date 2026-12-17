# Public repository safety

This repository is public (visibility verified on 2026-12-17). Every pushed
commit, including old revisions, can be read by others. Keep reusable procedures
here, but keep credentials and private operational evidence out of Git.

## Before committing or pushing

Install the pinned official Gitleaks release into the ignored `tools/bin/`
directory. The installer verifies the archive against the vendor's checksum:

```bash
bash scripts/security-install-gitleaks.sh
```

Stage only the files intended for publication, then check them:

```bash
git status --short
git add PATHS_YOU_REVIEWED
bash scripts/security-check-public-repo.sh --staged
```

The staged check blocks common private-artifact paths, checks whitespace and
scans added lines for secrets with redacted output. It does not display full
credential matches. Review the staged diff privately as well: automated scanners
do not understand every application's secrets or whether a service should be
public. Do not copy a potentially sensitive diff into chat or public logs.

Before pushing, scan the complete available Git history:

```bash
bash scripts/security-check-public-repo.sh --history
```

The GitHub workflow runs the same history scan with read-only repository access
and no deployment credentials. CI is a second check **after publication**; it
cannot prevent the original push from exposing a secret. The local checks are
therefore required. The initial review found four `key_sha256` digest fields,
not plaintext tokens. `.gitleaks.toml` narrowly documents that reviewed exception;
do not add broad directory or generic-key exceptions to make a scan pass.

Optional local enforcement uses the versioned hooks:

```bash
git config --local core.hooksPath .githooks
```

Check `git config --local --get core.hooksPath` first. If you already use custom
hooks, integrate these checks into them rather than replacing your existing
setup. Hooks need the local scanner installation; they fail closed if it is
missing. Clones do not automatically inherit this local Git setting. Do not
bypass a rejected check to publish unresolved findings.

## What stays private

- Tokens, passwords, private keys, OpenBao session/root/unseal material and
  complete environment dumps.
- Kubeconfigs, Terraform state/plan files, real `.tfvars`, machine inventories
  and decrypted/generated credential files.
- Backups, database exports, application payloads, raw logs, exact security
  findings, private host/IP mappings and investigation evidence.

Use OpenBao for credentials. Fetch them at runtime without shell tracing or
putting secret values in command arguments. Use hidden prompts when entering new
tokens. Store local backups and evidence in ignored directories with owner-only
permissions; ignored files are not encrypted automatically. Do not use
`git add -f` on these directories. Examples use placeholders; names of secret
keys and private Service DNS names can be documented without publishing values.

`.gitignore` does not protect a file already tracked or erase it from history.
If a real secret is found in published history, treat it as compromised, revoke
or rotate it at the provider, update its OpenBao value and consumers, then plan
history cleanup. Removing the latest file alone is insufficient. Coordinate
any history rewrite; do not force-push shared history without approval.

## Prevent unintended exposure

Keep administrative/internal services on private networks. OpenBao's public
tunnel routes must stay absent from Terraform and Cloudflare. Its ClusterIP
Service remains the endpoint for Kubernetes applications. Public ingress, DNS,
LoadBalancer/NodePort services, broad firewall permissions and Access-policy
bypasses need deliberate review; a secret scan cannot validate these changes.
Do not treat adding a hostname as authorization to expose a service.

Source: [Gitleaks project and usage](https://github.com/gitleaks/gitleaks).
