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

## Wazuh Daily Tasks and Telegram Summary

Configured on **2026-12-07** in the existing
[Wazuh daily → Notion investigation + Telegram](https://n8n.miak-it.com/workflow/wRLg8MIiHrQbudPr)
workflow. The schedule starts at **18:00 Europe/Berlin** each day, including DST.
The earlier five-minute notification schedule has been replaced.

This is a read of Wazuh's current Critical/High package vulnerability inventory
for **all reporting agents**, not a complete host scan. Wazuh continues its
independent hourly package inventories, 60-minute feed refreshes and 12-hour SCA
checks. Login, integrity, SCA and other alert types are outside this notification
flow. Reading inventory does not force a new scan or prove a host is online.

```text
18:00 Berlin systemd timer on local-svr
  → read complete vulnerability inventory with verified indexer TLS
  → read Wazuh task statuses through private n8n
  → reuse open host/package task, or create one with an AI investigation
  → at most one Telegram digest of new/recurrent tickets per Berlin date
```

### Ticket and notification rules

- One Notion **Tasks** record per affected **agent ID and package name**, grouping
  versions, architectures and CVEs that share the same package remediation.
  Records use Type `Bug`, Status `To Do`, actual highest Priority (`Critical` or
  `High`), and the existing **Homelab Observability Stack** project (`PRJ-18`).
- Query Notion before creating. Any matching task whose Status is not `Done`
  suppresses another ticket and another notification for that package. The title
  contains a durable `[wazuh:SHA256]` marker; retain it when editing titles.
- Changed CVEs or package versions refresh the existing open task's evidence.
  They do not create a second task or repeat Telegram notification. Updates carry
  a bounded evidence excerpt; the dashboard remains the full current inventory.
- A `Done` task does **not** immediately cause another alert while the same
  vulnerable package remains in inventory. A successful complete inventory must
  first show that package has no remaining Critical/High findings, and a later
  inventory must show it affected again. That recurrence can create a new task
  and appear in the next daily digest.
- Do not automatically close tasks because inventory disappears: an offline or
  unenrolled agent can also lose inventory. A human closes the task after
  remediation evidence is reviewed. Missing/archived tracked tasks cause a
  failure for review rather than silently creating duplicates.
- Send one message after that day's reconciliation **only when new/recurrent
  tickets are awaiting notification**. No daily repeat of still-open problems,
  and no empty all-clear message. The digest shows up to eight ticket links and
  links to the Tasks board for the remainder. The full CVE list, affected host,
  package versions, available conditions/remediation and references live in each
  task. Tickets created after a digest has already been sent remain pending until
  the next Berlin date.
- The first inspection found **1,547 findings in 34 host/package groups**;
  the pilot later read **1,237 findings across the same 34 groups** as the live
  inventory changed. The new ticket lifecycle includes this existing inventory; the old
  per-finding baseline no longer prevents a current problem from getting a task.
  The old delivered ledger remains intact as history.

### AI investigation and approval

Each newly created task receives a bounded investigation through the existing
`OpenAi account` credential and the instance-supported `gpt-5-mini` model. It can
search authoritative Ubuntu, Debian, CVE/NVD, CISA, Wazuh and kernel advisory
sources (at most two search tool calls). The model receives package/OS versions,
severity and a representative sample of up to 20 CVEs; the task retains the full
CVE list and up to 30 Wazuh remediation evidence entries. Private host names and
agent IDs are excluded from the AI request and search instructions.

The proposal must identify confirmed versus uncertain fixes, diagnostic commands,
maintenance/reboot impact, backup/rollback and verification steps, with sources.
It is labelled **AI-generated, unverified on the host, awaiting human approval**.
The AI has no SSH, command execution or infrastructure mutation tools. It cannot
apply fixes or close tickets. Proposed changes need the user's approval.
Model response storage is disabled at the API request level. The existing API
account incurs its normal model and search usage charges for new package tasks.

### Security and maintained configuration

- The original manual Telegram test branch is preserved. The inactive Notion
  ticket notification workflow and unrelated Wortfluss workflow are unchanged.
- Telegram and Notion credentials stay encrypted in n8n. No tokens or chat
  destination are committed. The poller reads the Wazuh manager's existing
  indexer credentials in memory and supplies them to curl on stdin.
- Indexer access stays on `127.0.0.1:9200` with the stack CA and hostname
  verification; no new firewall rule or public port is needed.
- n8n receives requests directly through the private Service ClusterIP, with an
  IP whitelist restricted to `192.168.8.140` and the node CNI gateway `10.42.0.1`.
  Private endpoints are `/webhook/wazuh-ticket-status`, `/webhook/wazuh-ticket`
  and `/webhook/wazuh-vulnerabilities`. Public access is rejected with HTTP 403.
  This relies on the trusted single-node network boundary. Add authenticated TLS
  before moving the sender to an untrusted network.
- State is root-owned SQLite at `/var/lib/wazuh-notify/delivered.sqlite3`, inside
  a `0700` directory. New `package_issues` and `daily_digests` tables record task
  linkage, clearance, pending notifications and successful digest dates. Preserve
  and back up this ledger. A process lock prevents overlapping runs.
- Successful/error execution payload saving and manual execution saving are
  disabled in production. Logs contain counts or generic failures, not secrets.
- `scripts/security-wazuh-notify.py` implements collection and lifecycle;
  `ansible/playbooks/61-wazuh-telegram.yml` maintains the installation and timer;
  `n8n/wazuh-daily-workflow.json` is the sanitized workflow reference. Resolve
  credential names and reuse the preserved manual test node's destination before
  applying its configuration. Update the existing workflow rather than importing
  an additional active copy.
- The canvas uses three connected stage groups. Its four independent triggers
  and the preserved single-node manual test action require eight top-level boxes;
  the test action cannot join another valid group without grouping a trigger or
  unrelated disconnected paths.

### Deployment, checks and rollback

Publish the n8n configuration first, then deploy:

```bash
cd /home/dev/Desktop/local-svr/homelab
ansible-playbook -i ansible/inventory.ini ansible/playbooks/61-wazuh-telegram.yml
```

If the Kubernetes n8n Service is recreated, discover its new ClusterIP and pass
`-e wazuh_notify_url=http://NEW_CLUSTER_IP:5678/webhook/wazuh-vulnerabilities`.
Verify that the source IP still matches the webhook whitelist.

Inspect the schedule and last service result:

```bash
ssh -i ~/.ssh/homelab msvr@192.168.8.140 \
  'sudo systemctl list-timers wazuh-telegram.timer; sudo systemctl show wazuh-telegram.service -p Result; sudo journalctl -u wazuh-telegram.service -n 15 --no-pager'
```

Read inventory and task counts without creating tickets or sending messages:

```bash
ssh -i ~/.ssh/homelab msvr@192.168.8.140 \
  'sudo /usr/local/sbin/security-wazuh-notify --dry-run'
```

An immediate ordinary run is `sudo systemctl start wazuh-telegram.service`.
It can create real tasks and sends at most one digest per Berlin date. For a
labelled end-to-end pilot of one real package issue use
`sudo /usr/local/sbin/security-wazuh-notify --pilot`. Repeating that pilot on the
same date reuses its task and does not send another test digest. Pilot dates have
an independent `test:` prefix so a pilot does not consume the scheduled digest.

Live pilot on 2026-12-07 created [TSK-283](https://app.notion.com/p/42fb677ed9b48141bfefdca254883fd4)
for a real Critical package issue with seven CVEs and an AI proposal, then sent
Telegram test digest message **127**. Repeating the pilot returned
`created_or_recovered: 0, refreshed: 0, digest_sent: false`; Notion still had one
matching task. A later evidence refresh updated that same task without another
digest. The first AI draft reached its output limit, so its final
validation criteria were completed with an explicit QA note. Future generation
is limited to 600 words and must return a completed response. The private ticket
endpoints reject public requests with HTTP 403. The timer shows its next run at
18:00 CET, and production execution payload retention is disabled.

Ten unit tests cover open-task suppression, clearance/reappearance, evidence
refresh, recovery after a lost creation acknowledgement, one digest per date,
failed delivery, missing tasks, stable scan timestamps, pilot selection and
incomplete pagination.

Delivery is at least once: a crash or ambiguous timeout after an external side
effect but before its acknowledgement is committed can duplicate a Telegram
message or evidence update. Notion's open-task lookup recovers a created task
after a lost response. An AI/Notion failure stops reconciliation without silently
marking remaining work complete; pending tasks/digests retry at the next run.
A complete daily snapshot can miss issues that appear and disappear between
runs, and cannot prove remediation without host verification.

Rollback: `sudo systemctl disable --now wazuh-telegram.timer` on `local-svr` and
stop `wazuh-telegram.service` if it is running. Preserve the SQLite ledger.
Unpublish the n8n workflow if stopping all Wazuh automation. Version
`dc247ffc-37cb-40f5-a382-ef4faa22ace5` contains the preceding individual Telegram
notification flow; version `600d7788-4c30-471b-897b-fd93f5655e4b` is the original
inactive manual delivery test. Restoring a workflow version does not revert the
host script/timer; restore the corresponding repository version as well.

## Sources

- Wazuh Docker deployment:
  https://documentation.wazuh.com/current/deployment-options/docker/wazuh-container.html
- Wazuh Linux agent deployment:
  https://documentation.wazuh.com/current/installation-guide/wazuh-agent/wazuh-agent-package-linux.html
- Wazuh indexer vulnerability inventory API:
  https://documentation.wazuh.com/current/user-manual/indexer-api/use-case.html
- Trivy Operator:
  https://aquasecurity.github.io/trivy-operator/
