#!/usr/bin/env python3
"""Back up a stopped n8n instance; never upgrade or stop workloads."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import uuid


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-target", required=True, help="SSH alias or user@host for the k3s storage node")
    parser.add_argument("--ssh-key", type=Path, help="Existing SSH key, if not configured in ~/.ssh/config")
    parser.add_argument("--backup-name", required=True, help="New directory name under ignored backups/n8n/")
    args = parser.parse_args()
    if not args.backup_name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for c in args.backup_name) or args.backup_name in (".", ".."):
        parser.error("Use a plain backup directory name, without slashes.")
    os.umask(0o077)
    kubectl = ["kubectl", "--kubeconfig", str(root / "kubeconfig")]

    def run(command, **kwargs):
        return subprocess.run(command, capture_output=True, check=True, timeout=180, **kwargs).stdout

    def get(*command):
        return json.loads(run(kubectl + list(command) + ["-o", "json"]))

    deployments = get("-n", "n8n", "get", "deploy")
    wanted = {"n8n", "n8n-worker", "n8n-task-runners"}
    found = {item["metadata"]["name"] for item in deployments["items"]}
    if not wanted <= found:
        sys.exit("Expected n8n Deployments are missing; nothing backed up.")
    if any(item["spec"].get("replicas", 1) != 0 for item in deployments["items"] if item["metadata"]["name"] in wanted):
        sys.exit("Stop all three n8n Deployments through GitOps first. No live changes were made.")
    pods = get("-n", "n8n", "get", "pods", "-l", "app.kubernetes.io/name=n8n")
    if pods["items"]:
        sys.exit("n8n pods still exist (including terminating pods). Wait for shutdown first.")
    backup = root / "backups/n8n" / args.backup_name
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    backup.chmod(0o700)
    print("Writing private backup:", backup)
    (backup / "deployments.json").write_text(json.dumps(deployments, indent=2))
    for filename, command in [
        ("n8n-secret.json", ["-n", "n8n", "get", "secret", "n8n", "-o", "json"]),
        ("argocd-application.json", ["-n", "argocd", "get", "app", "n8n", "-o", "json"]),
        ("migration-before.txt", ["-n", "database", "exec", "postgres-0", "--", "psql", "-U", "postgres", "-d", "n8n", "-Atc", "SELECT name FROM migrations ORDER BY id DESC LIMIT 1;"]),
    ]:
        (backup / filename).write_bytes(run(kubectl + command))
    data = run(kubectl + ["-n", "database", "exec", "postgres-0", "--", "pg_dump", "-U", "postgres", "-d", "n8n", "-Fc"])
    if not data.startswith(b"PGDMP") or len(data) < 1000:
        sys.exit("Invalid database dump. Partial backup is incomplete; do not upgrade.")
    (backup / "n8n-db.dump").write_bytes(data)
    remote_dump = "/tmp/n8n-backup-" + uuid.uuid4().hex + ".dump"
    try:
        run(kubectl + ["-n", "database", "cp", str(backup / "n8n-db.dump"), "postgres-0:" + remote_dump])
        contents = run(kubectl + ["-n", "database", "exec", "postgres-0", "--", "pg_restore", "--list", remote_dump])
        if b"workflow_entity" not in contents:
            sys.exit("Workflow table not found in dump. Do not upgrade.")
        (backup / "dump-contents.txt").write_bytes(contents)
    finally:
        run(kubectl + ["-n", "database", "exec", "postgres-0", "--", "rm", "-f", remote_dump])
    claim = get("-n", "n8n", "get", "pvc", "n8n-data")
    volume = get("get", "pv", claim["spec"]["volumeName"])
    storage_path = volume["spec"].get("hostPath", {}).get("path") or volume["spec"].get("local", {}).get("path")
    if not storage_path or not storage_path.startswith("/var/lib/rancher/k3s/storage/"):
        sys.exit("Unexpected volume location. Review storage before backing up; do not upgrade.")
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    if args.ssh_key:
        ssh += ["-i", str(args.ssh_key.expanduser())]
    archive = run(ssh + [args.ssh_target, shlex.join(["sudo", "-n", "tar", "-czf", "-", "-C", storage_path, "."])])
    if not archive.startswith(b"\x1f\x8b"):
        sys.exit("Invalid PVC archive. Do not upgrade.")
    (backup / "n8n-data.tgz").write_bytes(archive)
    (backup / "SHA256SUMS").write_text("".join(
        hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n"
        for path in sorted(backup.iterdir()) if path.is_file() and path.name != "SHA256SUMS"
    ))
    (backup / "COMPLETE").write_text("Database format/table listing and PVC gzip header validated. Full restore rehearsal not performed.\n")
    print("Backup complete. Includes encrypted application credentials and the decryption key: keep it private.")


if __name__ == "__main__":
    try:
        main()
    except (subprocess.SubprocessError, OSError, KeyError, ValueError):
        sys.exit("Backup failed; details suppressed to protect credentials. No upgrade was performed. Treat partial backup as incomplete.")
