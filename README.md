# My Homelab — Cloud Infrastructure, GitOps & Security

This public repository contains selected infrastructure definitions, Kubernetes
manifests and application code from my homelab project. I use it to put cloud
architecture training into practice and learn how infrastructure, deployment,
security and observability fit together.

## Public project material

- **Infrastructure as code:** Terraform-compatible definitions operated with OpenTofu.
- **GitOps:** Kubernetes manifests, Helm values and Argo CD configuration.
- **Secrets integration:** OpenBao and External Secrets references, without credential values.
- **Observability:** Prometheus, Grafana, Loki and Alloy configuration.
- **Security tooling:** Trivy/Renovate configuration and redacted repository secret checks.
- **Application code:** Selected services used in the project.

| Directory | Public contents |
| --- | --- |
| [terraform/](terraform/) | Infrastructure definitions and example inputs |
| [kubernetes/](kubernetes/) | Deployment manifests, Helm values and GitOps configuration |
| [apps/](apps/) | Selected application code |
| [ansible/](ansible/) | Example inventory and variables only |
| [scripts/](scripts/) | Repository secret-scan utilities only |

These are environment-specific configurations, not a ready-made installation.
Tracked deployment files include service domains and configuration references.
They remain public; this repository should not be treated as a private inventory.

## Private operational material

Internal guides, maintenance commands, administrative/recovery scripts,
operational playbooks, workflow exports and agent working notes are local-only
and excluded from Git. Detailed security reports, logs, backups, real inventories,
credentials, kubeconfigs, Terraform state/plans and real variable files are also
excluded. Application credentials are retrieved from OpenBao at runtime.

Local operational files are retained for the operator's separate private backup
process. They are deliberately absent from a fresh public checkout. Some manifests and
examples may refer to those local helpers; public clones do not include the full
administration toolkit.

Ignore rules and removal from the current branch do not erase files previously
published in Git history, forks or caches. No history rewrite is part of this
cleanup.

## Repository checks

Install the checksum-verified local scanner, then check staged additions before
committing and available Git history before pushing:

```bash
bash scripts/security-install-gitleaks.sh
bash scripts/security-check-public-repo.sh --staged
bash scripts/security-check-public-repo.sh --history
```

The staged guard also rejects internal-only paths, including attempts to force-add
ignored operator files. Versioned local hooks and a read-only GitHub Actions
workflow provide additional checks. Scanners do not establish that every
configuration is safe to publish; changes still need review.

## What this project represents

This is an evolving learning and operations project, without a claimed uptime
guarantee or formal compliance certification. I use AI assistance, review its
changes, validate results and take responsibility for the decisions I deploy.
