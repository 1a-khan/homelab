#!/usr/bin/env python3
"""Poll Wazuh inventory and acknowledge Telegram delivery through private n8n."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.request


def indexer_client():
    # Read the running manager's existing secret in memory, never argv or a file.
    result = subprocess.run(
        ["docker", "inspect", "single-node-wazuh.manager-1"],
        capture_output=True, check=True, text=True,
    )
    env = dict(x.split("=", 1) for x in json.loads(result.stdout)[0]["Config"]["Env"] if "=" in x)
    user, password = env["INDEXER_USERNAME"], env["INDEXER_PASSWORD"]
    ca = os.environ.get("WAZUH_CA", "/opt/wazuh-docker/single-node/config/wazuh_indexer_ssl_certs/root-ca.pem")

    def request(path, body, method="POST"):
        config = "user = " + json.dumps(user + ":" + password) + "\n"
        response = subprocess.run([
            "curl", "--silent", "--show-error", "--fail", "--noproxy", "*",
            "--max-time", "60", "--cacert", ca,
            "--resolve", "wazuh.indexer:9200:127.0.0.1", "--config", "-",
            "-X", method, "-H", "Content-Type: application/json",
            "--data-binary", json.dumps(body), "https://wazuh.indexer:9200/" + path,
        ], input=config, capture_output=True, text=True)
        if response.returncode:
            raise RuntimeError("Indexer request failed (response and credentials suppressed)")
        data = json.loads(response.stdout)
        if data.get("error") or data.get("timed_out") or data.get("_shards", {}).get("failed", 0):
            raise RuntimeError("Indexer returned an incomplete or failed search")
        return data
    return request


def inventory(request):
    page = request("wazuh-states-vulnerabilities-*/_search?scroll=2m", {
        "size": 500, "sort": ["_doc"], "track_total_hits": True,
        "query": {"terms": {"vulnerability.severity": ["Critical", "High"]}},
    })
    records, scroll = [], None
    total = page["hits"]["total"]["value"]
    try:
        while True:
            scroll = page.get("_scroll_id", scroll)
            hits = page["hits"]["hits"]
            records.extend(hit["_source"] for hit in hits)
            if not hits:
                break
            if not scroll:
                raise RuntimeError("Missing search pagination cursor")
            page = request("_search/scroll", {"scroll": "2m", "scroll_id": scroll})
        if len(records) != total:
            raise RuntimeError("Incomplete vulnerability inventory")
        return records
    finally:
        if scroll:
            request("_search/scroll", {"scroll_id": [scroll]}, "DELETE")


def finding(source):
    agent, package, vuln = source["agent"], source["package"], source["vulnerability"]
    if vuln["severity"] not in ("Critical", "High"):
        raise ValueError("Unexpected severity")
    identity = [agent["id"], vuln["id"], package["name"], package["version"],
                package.get("architecture", ""), package.get("path", ""), vuln["severity"]]
    key = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    return {
        "key": key, "host": agent["name"], "agent_id": agent["id"],
        "severity": vuln["severity"], "cve": vuln["id"],
        "package": package["name"], "version": package["version"],
        "architecture": package.get("architecture", ""),
        "condition": vuln.get("scanner", {}).get("condition", ""),
        "remediation": vuln.get("remediation", ""),
        "reference": vuln.get("reference", ""),
        "detected_at": vuln.get("detected_at", ""),
        "under_evaluation": vuln.get("under_evaluation", False),
    }


def deliver(url, record):
    # ClusterIP service only; do not send inventory through the public ingress.
    request = urllib.request.Request(url, data=json.dumps(record).encode(),
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=90) as response:
        ack = json.load(response)
    if ack.get("delivered") is not True or ack.get("key") != record["key"] or not ack.get("message_id"):
        raise RuntimeError("n8n did not acknowledge Telegram delivery")
    return ack


def process(db, records, send, baseline=False, limit=10):
    sent = skipped = 0
    for record in records:
        if db.execute("SELECT 1 FROM delivered WHERE key=?", (record["key"],)).fetchone():
            skipped += 1
            continue
        if not baseline and sent >= limit:
            continue
        ack = {} if baseline else send(record)
        db.execute("INSERT INTO delivered(key, message_id) VALUES (?, ?)",
                   (record["key"], ack.get("message_id")))
        db.commit()
        sent += 1
    return sent, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true", help="Suppress current backlog on initial setup only")
    parser.add_argument("--test-id", help="Send one real finding labelled TEST; same ID is deduplicated")
    args = parser.parse_args()
    os.umask(0o077)
    state = Path(os.environ.get("WAZUH_NOTIFY_STATE", "/var/lib/wazuh-notify"))
    state.mkdir(parents=True, exist_ok=True)
    with (state / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = sqlite3.connect(state / "delivered.sqlite3")
        db.execute("CREATE TABLE IF NOT EXISTS delivered (key TEXT PRIMARY KEY, message_id INTEGER, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY)")
        initialized = db.execute("SELECT 1 FROM metadata WHERE key='baseline'").fetchone()
        if args.baseline and initialized:
            raise RuntimeError("Baseline already initialized; refusing to suppress new findings")
        if not args.baseline and not initialized:
            raise RuntimeError("Initialize once with --baseline before enabling notifications")
        records = [finding(source) for source in inventory(indexer_client())]
        if args.test_id:
            if not records:
                raise RuntimeError("No Critical/High finding available for the real-inventory test")
            record = records[0].copy()
            record.update(key="test:" + args.test_id, test=True)
            records = [record]
        url = os.environ.get("WAZUH_NOTIFY_URL", "http://10.43.8.118:5678/webhook/wazuh-vulnerabilities")
        sent, skipped = process(db, records, lambda r: deliver(url, r), baseline=args.baseline)
        if args.baseline:
            db.execute("INSERT INTO metadata(key) VALUES ('baseline')")
            db.commit()
        print(json.dumps({"mode": "baseline" if args.baseline else "test" if args.test_id else "poll",
                          "inventory": len(records), "recorded": sent, "already_seen": skipped}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Never dump subprocess output, request bodies, Docker environment or tokens.
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print("Wazuh notification failed: " + detail, file=sys.stderr)
        sys.exit(1)
