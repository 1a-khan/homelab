# Security Monitoring

## Roles

- Wazuh runs on `local-svr` for continuous host security, package/CVE visibility,
  login events, and file integrity signals.
- Trivy Operator runs in k3s for Kubernetes workload vulnerability,
  misconfiguration, secret, RBAC, and outdated API reports.
- Renovate watches repo dependencies and opens pull requests for old images,
  Helm charts, and OpenTofu providers.
- OpenVAS is paused for now. Add it later only for LAN/public network scans.

## Wazuh Manager And Local Agent

Wazuh is deployed with the official single-node Docker Compose stack under:

```text
/opt/wazuh-docker/single-node
```

Run:

```bash
cd /home/dev/Desktop/local-svr/homelab/ansible
ansible-playbook -i inventory.ini playbooks/60-wazuh-local-svr.yml
```

Dashboard:

```text
https://192.168.8.140:9443
```

The official Docker stack starts with default credentials. Rotate the Wazuh
passwords immediately after the first successful login.

## Laptop Wazuh Agent

Install the Wazuh agent on this laptop and enroll it into the local Wazuh manager:

```bash
cd /home/dev/Desktop/local-svr/homelab/ansible
ansible-playbook -i inventory.localhost.ini playbooks/65-wazuh-agent-laptop.yml --ask-become-pass
```

The laptop agent name is `dev-laptop`, and it reports to `192.168.8.140`.

## Trivy Operator

Trivy Operator is defined as an Argo CD Helm application in:

```text
kubernetes/platform/argocd/applications/platform.yml
kubernetes/platform/trivy-operator
```

After pushing to `main`, refresh Argo CD:

```bash
kubectl --kubeconfig kubeconfig -n argocd annotate application homelab-apps \
  argocd.argoproj.io/refresh=hard --overwrite
```

Check reports:

```bash
kubectl --kubeconfig kubeconfig get vulnerabilityreports -A
kubectl --kubeconfig kubeconfig get configauditreports -A
kubectl --kubeconfig kubeconfig get exposedsecretreports -A
kubectl --kubeconfig kubeconfig get rbacassessmentreports -A
```

## Local Trivy Repo Scan

Optional local scan:

```bash
scripts/security-trivy-repo-scan.sh
```

## Wazuh Security Briefing

Generate a Markdown briefing from Wazuh agents, SCA/CIS results,
vulnerability inventory, and alert summaries:

```bash
cd /home/dev/Desktop/local-svr/homelab
scripts/security-wazuh-report.sh
```

Reports are saved under:

```text
security-reports/
```

Use the newest report as the input for remediation planning. The report includes
an AI planning prompt at the bottom so we can turn Wazuh findings into practical
Ansible, OpenTofu, Kubernetes, backup, and maintenance-window tasks.

Recommended rhythm:

```text
Daily:   check notification health and review Wazuh dashboard
Weekly:  generate Wazuh security briefing
Monthly: review remediation plan and run safe maintenance playbook
After updates: generate a new report and compare vulnerability counts
```

## Wazuh Telegram Notifications

Configured and verified on **2026-12-07** on `local-svr` (`192.168.8.140`),
Wazuh `4.14.7`. The existing n8n workflow
[Wazuh Critical/High → Telegram](https://n8n.miak-it.com/workflow/wRLg8MIiHrQbudPr)
was previously named `Telegram Delivery Test (temp)`. Its original manual trigger,
Telegram test node, credentials, destination and connection are preserved. A new
private webhook branch uses the same `Telegram account` credential and chat.
The inactive `New Notion Ticket → Telegram Notification` workflow was inspected
and left unchanged, including its inactive status.

Flow:

```text
wazuh-telegram.timer (every five minutes, up to 15 seconds jitter)
  → local Python poller → TLS-verified localhost Wazuh indexer
  → private n8n ClusterIP webhook → format → existing Telegram credential/chat
  → delivery acknowledgement → persistent SQLite deduplication
```

The poller reads `wazuh-states-vulnerabilities-*`, including all search pages.
It rejects timed-out, partial and failed searches. Critical and High findings
include host/agent, severity, CVE, package/version/architecture, detection time,
affected-package condition, remediation and advisory references when available.
If Wazuh supplies no fix, the message explicitly says so; it does not invent a
fixed version. Messages use escaped HTML, bounded field lengths and no link previews.

The first baseline suppressed **1,547 existing findings**. Only newly observed
identities are sent after that baseline. Identity comprises agent ID, CVE,
package, version, architecture, path and severity. A severity escalation or new
affected package version can therefore notify again. Timestamps and index
document IDs do not cause repeats. The durable ledger is
`/var/lib/wazuh-notify/delivered.sqlite3`, owned by root in a `0700` directory.
Do not delete it during upgrades or routine rollback. Previously seen identities
remain suppressed even if they disappear and later return unchanged.

At most ten new findings are delivered per run; remaining current findings are
picked up on later polls. The process uses an exclusive lock to prevent overlap.
It records a delivery only after n8n returns Telegram's successful message ID.
Failed deliveries remain eligible for the next poll. Delivery is at least once:
an ambiguous timeout or crash after Telegram accepts a message but before the
ledger commit can cause a repeat. There is no transactional exactly-once API
across Telegram and SQLite. Findings that appear and disappear entirely between
polls cannot be detected by inventory polling. The five-minute timer does not
change hourly agent inventories, 60-minute feed refreshes or 12-hour SCA scans.

### Security and maintained files

- No Telegram token was exported, copied to the manager, or stored in Git.
  n8n continues to manage its existing encrypted Telegram credential.
- The poller reads the manager container's existing indexer username/password
  in memory. Credentials are supplied to curl over stdin, never command-line
  arguments or files; subprocess output and failures are not dumped to logs.
  This uses the existing manager indexer account's permissions.
- Indexer access stays on `127.0.0.1:9200` with the stack's CA and hostname
  verification. No firewall rule, public port or Wazuh manager restart was needed.
- The webhook accepts only `192.168.8.140` and the node CNI gateway `10.42.0.1`.
  The poller uses `http://10.43.8.118:5678/webhook/wazuh-vulnerabilities` directly,
  without a proxy or public ingress. This relies on the trusted local node/network
  boundary rather than a new shared secret. Keep these IPs restricted; do not
  broaden the whitelist to the LAN or all pods. If moving across nodes or untrusted
  networks, add authenticated TLS transport before moving the sender.
- Public requests, including a spoofed forwarded-IP request, were rejected by
  n8n with HTTP 403 (`IP is not allowed to access the webhook!`).
- Successful/error execution payload saving and manual execution saving are
  disabled for this workflow. The journal contains counts or generic failures,
  rather than inventory or credentials. Telegram necessarily receives the
  selected host/package/CVE data.
- `scripts/security-wazuh-notify.py` contains the poller;
  `ansible/playbooks/61-wazuh-telegram.yml` maintains the installation and timer;
  `n8n/wazuh-notification-branch.json` records the sanitized new branch. Substitute
  the existing manual test node's chat ID and credential reference before applying
  that branch elsewhere. The destination itself is intentionally absent from Git.

### Deployment and operations

First verify/publish the n8n branch above. The Ansible playbook baselines only a
new installation and preserves the existing ledger when rerun:

```bash
cd /home/dev/Desktop/local-svr/homelab
ansible-playbook -i ansible/inventory.ini ansible/playbooks/61-wazuh-telegram.yml
```

If the n8n Kubernetes Service is recreated, discover its new ClusterIP and pass
`-e wazuh_notify_url=http://NEW_CLUSTER_IP:5678/webhook/wazuh-vulnerabilities`
to the playbook. Confirm the node/CNI source IP still matches the webhook whitelist.

Check the timer, trigger an immediate poll, and inspect its count-only log:

```bash
ssh -i ~/.ssh/homelab msvr@192.168.8.140 \
  'sudo systemctl list-timers wazuh-telegram.timer; sudo systemctl start wazuh-telegram.service; sudo journalctl -u wazuh-telegram.service -n 15 --no-pager'
```

To send a deliberately labelled test using one current Critical/High finding,
choose a unique test ID. Reusing an ID verifies deduplication without resending:

```bash
ssh -i ~/.ssh/homelab msvr@192.168.8.140 \
  'sudo /usr/local/sbin/security-wazuh-notify --test-id MY_UNIQUE_TEST_ID'
```

Verification on 2026-12-07: test ID `setup-20261207` delivered one clearly labelled
real-inventory sample, acknowledged with Telegram message ID **106**. Repeating
the ID returned `recorded: 0, already_seen: 1`. An ordinary poll returned
`inventory: 1547, recorded: 0, already_seen: 1547`. Five Python tests cover
deduplication, retry after failure, baseline/rate limiting, identity/escalation
and incomplete pagination. Formatter checks cover remediation, HTML escaping,
message length and rejection of lower severities.
The installed systemd service also completed with `Result=success` and
`ExecMainStatus=0`; the five-minute timer is enabled. Readback confirmed the n8n
draft is published, the original manual branch is preserved, and the Notion
workflow is unchanged. Repository checks found no new tokens, private keys or
private Telegram destination in the five changed files.

If initial baselining is interrupted before completion, stop the timer and rerun
`sudo /usr/local/sbin/security-wazuh-notify --baseline` after fixing the error.
It refuses to rebaseline an already initialized ledger. Preserve the ledger;
restore it from a trusted host backup if lost rather than silently suppressing
new findings with a fresh baseline.

Rollback: `sudo systemctl disable --now wazuh-telegram.timer` on `local-svr`.
Stop `wazuh-telegram.service` if it is currently running. In n8n, unpublish this
workflow and restore original version `600d7788-4c30-471b-897b-fd93f5655e4b` if
desired; that original workflow was inactive. Retain the SQLite ledger for a
later re-enable. No Wazuh stack configuration needs to be restored.

## Sources

- Wazuh Docker deployment:
  https://documentation.wazuh.com/current/deployment-options/docker/wazuh-container.html
- Wazuh Linux agent deployment:
  https://documentation.wazuh.com/current/installation-guide/wazuh-agent/wazuh-agent-package-linux.html
- Wazuh indexer vulnerability inventory API:
  https://documentation.wazuh.com/current/user-manual/indexer-api/use-case.html
- Trivy Operator:
  https://aquasecurity.github.io/trivy-operator/
