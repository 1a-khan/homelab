# Repository operating rules

This repository is PUBLIC. Treat every commit, issue, pull request, and CI log
as visible to the internet. Follow these rules for future maintenance sessions.

- Document every infrastructure/application update in the same change: exact
  commands or reusable script, prerequisites, before/after versions, expected
  service interruption, backup location, verification, rollback, and remaining
  work. Link the runbook in the final response. Do not claim a kernel update or
  reboot merely because a newer kernel package is installed.
- Prefer existing Ansible playbooks and GitOps manifests. Keep live changes and
  desired configuration consistent. Check for running Argo CD operations before
  manual intervention; a reconciliation pause alone may not stop an operation
  already in progress. Never run old/new n8n processes against a shared database
  during an upgrade.
- Put reusable, sanitized instructions in `docs/`. Put raw logs, vulnerability
  findings, host/IP inventories, exact incident evidence, backup artifacts and
  private operational details only in ignored `maintenance-reports/`,
  `security-reports/`, or `backups/`, with restrictive permissions.
- Keep tokens/passwords/keys in OpenBao. Obtain them at runtime without printing
  them, passing them in command arguments, or writing shell history. Use hidden
  prompts for user-provided secrets. Never dump complete environments, decoded
  Kubernetes Secrets, kubeconfigs, Terraform state/plans, credentials or OpenBao
  initialization/unseal material into tool output, docs, commits or CI logs.
- Review staged file names and contents privately before committing. Run the
  staged secret check before each commit and the history check before pushing.
  `.gitignore` is not a scanner and does not remove previously committed secrets.
  Do not force-add ignored operational files or silently suppress scanner findings.
  If a real credential is already public, stop publication, report its identity
  without its value, and arrange revocation/rotation. Do not rewrite shared Git
  history without explicit authorization.
- Administrative and internal services default to private access. OpenBao has
  NO public Cloudflare tunnel route. Keep its Kubernetes Service private; use
  localhost-only port forwarding or a private network for administration. Do not
  reintroduce public DNS/tunnel routes, NodePorts, broad firewall permissions,
  unauthenticated endpoints, or access-policy bypasses as a convenience fix.
- Public-safe examples use placeholders for user/host/private addresses. Public
  service domains already managed in manifests are not secrets, but introducing
  a URL or DNS record never authorizes publishing a private service.
- Report checks actually performed, their limitations, whether changes were
  committed/pushed, and anything awaiting a maintenance window. A clean secret
  scan is useful evidence, not proof that all data or configurations are safe.

See [maintenance runbook](docs/maintenance-runbook.md) and
[public repository safety](docs/public-repository-safety.md).
