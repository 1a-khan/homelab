# Repeatable maintenance

Run commands from the repository root. Read each stage and its expected result
before executing it. These are instructions for a future maintenance window;
creating this runbook did not update packages, restart services, or reboot a host.
Store host names, exact vulnerability findings and raw output in the ignored
`maintenance-reports/` directory, not in this public document.

## Record every change

For every future update, document the reason, current and target versions,
dependencies, exact commands/script arguments, expected downtime, backup and
rollback, checks and their results, and remaining work. Public documentation
contains reusable steps; the corresponding private report contains the actual
host details, timestamps and evidence. Record what actually ran, including
failed attempts and corrections. See [public repository safety](public-repository-safety.md).

## Server packages and kernel

Reuse the existing Ansible maintenance playbook. It defaults to collecting a
report, with package changes and reboot disabled. Supply your ignored local
inventory; do not copy private inventory values into this document.

```bash
ansible-playbook -i ansible/inventory.ini ansible/playbooks/70-maintenance-upgrade.yml
```

This collects kernel, uptime, package, storage, Kubernetes and service evidence
under `maintenance-reports/`. It writes diagnostic files but does not install
updates. Review failures manually: the diagnostic tasks intentionally tolerate
errors and are not an automated readiness verdict.

After backups, review of package candidates/vendor fixes and the maintenance
window, apply safe package upgrades without rebooting:

```bash
ansible-playbook -i ansible/inventory.ini ansible/playbooks/70-maintenance-upgrade.yml \
  -e maintenance_upgrade_apply=true
```

To also permit a reboot when `/var/run/reboot-required` exists:

```bash
ansible-playbook -i ansible/inventory.ini ansible/playbooks/70-maintenance-upgrade.yml \
  -e maintenance_upgrade_apply=true -e maintenance_reboot_if_required=true
```

The final command can interrupt every service on a single-node k3s server.
Arrange console/recovery access and ensure OpenBao can be unsealed after reboot
if necessary. It is not safe to infer that a newer installed kernel is running.

For a reboot-only operation after already installed updates, use your existing
SSH host alias (replace `YOUR_SERVER_ALIAS`), after arranging the same window:

```bash
ssh YOUR_SERVER_ALIAS 'uname -r; test ! -f /var/run/reboot-required || cat /var/run/reboot-required'
ssh YOUR_SERVER_ALIAS 'sudo systemctl reboot'
```

After reconnection, verify the loaded kernel and services:

```bash
ssh YOUR_SERVER_ALIAS 'uname -r; uptime; systemctl --failed --no-pager'
kubectl --kubeconfig kubeconfig get nodes
kubectl --kubeconfig kubeconfig get pods -A
kubectl --kubeconfig kubeconfig get clustersecretstore openbao
```

Check OpenBao seal state, application endpoints, monitoring and a fresh Wazuh
inventory. Keep the previous bootable kernel until validation is complete. If
the new kernel cannot boot, use the console/bootloader to select the previous
kernel; package upgrades may require separate recovery from backups. Do not
remove old kernels as part of this generic procedure.

OpenBao uses a 3-of-5 Shamir seal in this deployment. Have three distinct keys
available privately before a server reboot. After Kubernetes and the OpenBao pod
return, check status and, if sealed, unseal from your local interactive terminal:

```bash
kubectl --kubeconfig kubeconfig -n openbao exec openbao-0 -- bao status
bash scripts/openbao-unseal-k3s.sh
```

The helper invokes OpenBao's own hidden terminal prompt three times; it does not
put key values in command arguments. Do not paste keys into chat, command lines,
logs, or documentation. Verify `Sealed false` before expecting secret-dependent
applications and External Secrets reconciliation to recover.

If the store still reports an error from the sealed interval, request a provider
recheck, then wait for it to be Ready **before** refreshing dependent secrets:

```bash
kubectl --kubeconfig kubeconfig annotate clustersecretstore openbao \
  force-sync="$(date +%s)" --overwrite
kubectl --kubeconfig kubeconfig wait --for=condition=Ready \
  clustersecretstore/openbao --timeout=90s
```

For each affected ExternalSecret referencing that store, replace the namespace
and resource name below. These annotations request reconciliation without
printing or manually replacing secret values:

```bash
kubectl --kubeconfig kubeconfig -n YOUR_APP_NAMESPACE annotate externalsecret \
  YOUR_EXTERNAL_SECRET force-sync="$(date +%s)" --overwrite
kubectl --kubeconfig kubeconfig -n YOUR_APP_NAMESPACE wait --for=condition=Ready \
  externalsecret/YOUR_EXTERNAL_SECRET --timeout=90s
```

Do not force-refresh unrelated dynamic credential generators as part of this
procedure. Check application readiness and a read-only functional request after
secret synchronization; retained Kubernetes Secrets can let a pod run even while
its ExternalSecret status reports a provider error.

## n8n: server, worker and runners

All three components must use matching versions. Review vendor release notes
and major-version migration requirements before choosing a pinned release.
Take a complete database/PVC/encryption-key backup; image rollback alone does
not reverse database migrations.

The helpers below separate desired Git state from the live cluster. Every
published stage must finish before the next stage. This avoids an in-progress
Argo CD sync undoing an imperative scale/image change. Do not use a
`skip-reconcile` annotation alone as a guarantee that a running sync has stopped.

### 1. Inspect and stop through GitOps

```bash
kubectl --kubeconfig kubeconfig -n argocd get app n8n
kubectl --kubeconfig kubeconfig -n n8n get deploy,pods
kubectl --kubeconfig kubeconfig -n database exec postgres-0 -- \
  psql -U postgres -d n8n -Atc "SELECT status,count(*) FROM execution_entity GROUP BY status;"
```

Wait for running/waiting work to be understood and drained appropriately; the
status query alone is not a guarantee of an empty queue. Schedule downtime for
webhooks, schedules and the editor. Then set all three desired replicas to zero:

```bash
python3 scripts/n8n-maintenance-config.py --mode stop
git diff -- kubernetes/apps/n8n/n8n.yml
git add kubernetes/apps/n8n/n8n.yml
bash scripts/security-check-public-repo.sh --staged
git commit -m 'Pause n8n for coordinated maintenance'
bash scripts/security-check-public-repo.sh --history
git push origin HEAD:main
kubectl --kubeconfig kubeconfig -n argocd annotate app n8n argocd.argoproj.io/refresh=hard --overwrite
```

Wait until Argo CD has synced this commit and all n8n pods have terminated:

```bash
kubectl --kubeconfig kubeconfig -n argocd get app n8n
kubectl --kubeconfig kubeconfig -n n8n get deploy,pods
kubectl --kubeconfig kubeconfig -n n8n wait --for=delete pod \
  -l app.kubernetes.io/name=n8n --timeout=180s
```

### 2. Back up the stopped instance

Replace the example alias and backup name. The SSH alias must reach the node
hosting n8n's local-path PVC; `sudo -n tar` must be allowed there. Add
`--ssh-key ~/.ssh/YOUR_EXISTING_KEY` if needed. No password is passed in arguments.

```bash
python3 scripts/n8n-backup-k3s.py \
  --ssh-target YOUR_SERVER_ALIAS \
  --backup-name pre-upgrade-OLD-to-NEW-YYYYMMDD
```

The helper refuses running n8n Deployments/pods and refuses an existing output
directory. It saves the PostgreSQL dump, PVC archive, Kubernetes Secret,
Deployment/Application metadata and last migration. It validates the dump using
`pg_restore --list` inside the database pod and removes that temporary copy.
It prints no secret values. The directory is mode 0700 and new files are 0600.

Only proceed after `COMPLETE` exists. Verify checksums:

```bash
cd backups/n8n/pre-upgrade-OLD-to-NEW-YYYYMMDD
sha256sum --check SHA256SUMS
cd ../../..
```

The Secret backup contains the credential decryption key; the dump and archive
contain private application data. They are ignored by Git but are not encrypted
by this helper. Protect access and include them in your private encrypted/off-host
backup process. Dump parsing does not replace a full restore rehearsal.

### 3. Start only the new main process

The version below is the release used on 2026-12-17, not a forever-current target.
Choose the reviewed version for your next window.

```bash
python3 scripts/n8n-maintenance-config.py --mode main --version 2.50.14
kubectl --kubeconfig kubeconfig apply --dry-run=server -f kubernetes/apps/n8n/n8n.yml
git diff -- kubernetes/apps/n8n/n8n.yml
git add kubernetes/apps/n8n/n8n.yml
bash scripts/security-check-public-repo.sh --staged
git commit -m 'Upgrade n8n main and prepare matching worker and runner images'
bash scripts/security-check-public-repo.sh --history
git push origin HEAD:main
kubectl --kubeconfig kubeconfig -n argocd annotate app n8n argocd.argoproj.io/refresh=hard --overwrite
```

First verify Argo CD reports the new commit as Synced. Then wait for main rollout
and review migrations. Worker and runners must still have zero replicas:

```bash
kubectl --kubeconfig kubeconfig -n argocd get app n8n
kubectl --kubeconfig kubeconfig -n n8n rollout status deploy/n8n --timeout=300s
kubectl --kubeconfig kubeconfig -n n8n get deploy,pods
kubectl --kubeconfig kubeconfig -n n8n logs deploy/n8n --tail=80
kubectl --kubeconfig kubeconfig -n n8n exec deploy/n8n -- n8n --version
```

Logs are private operational output. Do not copy raw output into public issues
or docs; never print complete environments or Secrets when debugging startup.
If migrations or health fail, keep workers stopped and investigate before continuing.

### 4. Start matching worker and runners

```bash
python3 scripts/n8n-maintenance-config.py --mode all
git diff -- kubernetes/apps/n8n/n8n.yml
git add kubernetes/apps/n8n/n8n.yml
bash scripts/security-check-public-repo.sh --staged
git commit -m 'Resume n8n worker and task runners after main upgrade'
bash scripts/security-check-public-repo.sh --history
git push origin HEAD:main
kubectl --kubeconfig kubeconfig -n argocd annotate app n8n argocd.argoproj.io/refresh=hard --overwrite
```

After Argo CD syncs that commit, verify rollouts, matching images and an actual
read-only representative workflow. Running/Ready status alone does not prove a
worker's broker and code runner are ready:

```bash
kubectl --kubeconfig kubeconfig -n n8n rollout status deploy/n8n-worker --timeout=300s
kubectl --kubeconfig kubeconfig -n n8n rollout status deploy/n8n-task-runners --timeout=300s
kubectl --kubeconfig kubeconfig -n n8n get deploy,pods
kubectl --kubeconfig kubeconfig -n n8n logs deploy/n8n-worker --tail=30
kubectl --kubeconfig kubeconfig -n argocd get app n8n
```

Do not run a notification-producing workflow just to test an update. In the
2026-12-17 session, the existing private Wazuh ticket-status endpoint was used
to read Notion task statuses through the worker/JavaScript runner. Its private
address, response and execution evidence are in the ignored maintenance report.

### Rollback

Do not blindly `rollout undo` after migrations. Publish the stop stage again and
wait for every n8n process to terminate. Decide whether to revert supported
migrations using the recorded boundary or restore the pre-update database.
A database restore discards changes after backup and needs a deliberate recovery
decision. Restore only n8n's database/PVC/Secret as required; never replace the
shared PostgreSQL cluster or unrelated databases. Verify credentials and use
the same encryption key. Then publish the previous matching image versions,
start main, validate, and finally start worker/runners using the stages above.
The exported Deployment backup intentionally has replicas zero. A tested full
database-restore procedure is still required before treating rollback as rehearsed.

## What actually changed on 2026-12-17

- n8n server, worker and runners: 2.44.5 → 2.50.14; private backup captured,
  database dump parsed, editor/queue/JS runner/Notion read verified.
- Windmill: four Deployments scaled to zero; ingress excluded from GitOps and
  removed live; tunnel route removed. PVCs and database retained.
- OpenBao: user removed public tunnel routes; live configuration was verified
  and matching Terraform routes removed. Internal service access verified.
- Monitoring token: saved via `python3 scripts/cloudflare-store-monitoring-token.py`.
  The token is entered at a hidden prompt, validated, stored in a separate
  OpenBao path, and read back for verification without printing it.
- No kernel was installed during the initial application maintenance. A later
  user-authorized reboot activated the newer kernel that Ubuntu had already
  installed. The user unsealed OpenBao locally afterward. Exact kernel versions,
  timings and recovery evidence are in the private reboot report. Installed,
  running and recommended versions are distinct.

The actual session used imperative scale/image operations during maintenance.
Argo CD reconciliation caused additional restarts; the GitOps stages above are
the recommended repeat procedure and are not presented as the exact historical
sequence. Detailed actual commands, results, errors and private host values
belong in `maintenance-reports/2026-12-17-security/`.

Vendor guidance: [n8n coordinated queue-mode updates and rollback](https://docs.n8n.io/deploy/host-n8n/keep-n8n-running/update-n8n.md).
