#!/usr/bin/env python3
"""Reconcile Wazuh package tasks and send one daily digest through private n8n."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.request
from zoneinfo import ZoneInfo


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
        "package_path": package.get("path", ""),
        "condition": vuln.get("scanner", {}).get("condition", ""),
        "remediation": vuln.get("remediation", ""),
        "reference": vuln.get("reference", ""),
        "detected_at": vuln.get("detected_at", ""),
        "under_evaluation": vuln.get("under_evaluation", False),
        "os": source.get("host", {}).get("os", {}).get("full", ""),
    }


def webhook(url, record):
    # ClusterIP service only; do not send inventory through the public ingress.
    request = urllib.request.Request(url, data=json.dumps(record).encode(),
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=240) as response:
        ack = json.load(response)
    return ack


def package_issues(records):
    groups = {}
    for record in records:
        key = hashlib.sha256(json.dumps([record["agent_id"], record["package"]]).encode()).hexdigest()
        issue = groups.setdefault(key, {
            "issue_key": key, "host": record["host"], "agent_id": record["agent_id"],
            "package": record["package"], "os": record.get("os", ""), "findings": [],
        })
        issue["findings"].append(record)
    for issue in groups.values():
        issue["findings"].sort(key=lambda f: (f["severity"] != "Critical", f["cve"], f["version"],
                                            f.get("architecture", ""), f.get("package_path", "")))
        issue["severity"] = issue["findings"][0]["severity"]
        stable = [{k: v for k, v in f.items() if k not in ("detected_at", "key")}
                  for f in issue["findings"]]
        issue["fingerprint"] = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
    return groups


def initialize(db):
    db.row_factory = sqlite3.Row
    # Keep the original delivered table as historical evidence; never erase it.
    db.execute("""CREATE TABLE IF NOT EXISTS package_issues (
        issue_key TEXT PRIMARY KEY, ticket_id TEXT, url TEXT, payload TEXT,
        fingerprint TEXT, cleared INTEGER DEFAULT 0, pending INTEGER DEFAULT 0)""")
    db.execute("CREATE TABLE IF NOT EXISTS daily_digests (day TEXT PRIMARY KEY, message_id INTEGER)")
    db.commit()


def reconcile(db, groups, tickets, ensure, present_keys=None):
    """An open ticket owns the package issue until Done AND observed cleared."""
    by_id = {ticket["id"]: ticket for ticket in tickets}
    open_by_key = {ticket["issue_key"]: ticket for ticket in tickets if ticket["status"] != "Done"}
    present_keys = set(groups) if present_keys is None else present_keys
    for row in db.execute("SELECT * FROM package_issues").fetchall():
        if row["issue_key"] not in present_keys:
            db.execute("UPDATE package_issues SET cleared=1 WHERE issue_key=?", (row["issue_key"],))
    db.commit()
    created = refreshed = 0
    for key, issue in groups.items():
        row = db.execute("SELECT * FROM package_issues WHERE issue_key=?", (key,)).fetchone()
        existing = open_by_key.get(key)
        payload = json.dumps(issue)
        if existing:
            if row and row["fingerprint"] != issue["fingerprint"]:
                result = ensure({**issue, "refresh": True})
                if result.get("ticket_id") != existing["id"]:
                    raise RuntimeError("Ticket refresh did not acknowledge the existing task")
                refreshed += 1
            pending = row["pending"] if row else 0
            db.execute("INSERT OR REPLACE INTO package_issues VALUES (?, ?, ?, ?, ?, 0, ?)",
                       (key, existing["id"], existing["url"], payload, issue["fingerprint"], pending))
            db.commit()
            continue
        if row and row["ticket_id"]:
            previous = by_id.get(row["ticket_id"])
            if not previous:
                raise RuntimeError("Tracked task is missing or archived; refusing to create a duplicate")
            if previous["status"] != "Done" or not row["cleared"]:
                continue
        # Persist intent before the external write so a lost response is recoverable.
        db.execute("INSERT OR REPLACE INTO package_issues VALUES (?, NULL, NULL, ?, ?, 0, 1)",
                   (key, payload, issue["fingerprint"]))
        db.commit()
        result = ensure({**issue, "refresh": False})
        if result.get("issue_key") != key or not result.get("ticket_id") or not result.get("url"):
            raise RuntimeError("n8n did not acknowledge a Notion task")
        db.execute("UPDATE package_issues SET ticket_id=?, url=? WHERE issue_key=?",
                   (result["ticket_id"], result["url"], key))
        db.commit()
        created += 1
    return created, refreshed


def digest(db, day, send, inventory_count, test=False):
    if db.execute("SELECT 1 FROM daily_digests WHERE day=?", (day,)).fetchone():
        return False
    pending = db.execute("SELECT * FROM package_issues WHERE pending=1 AND ticket_id IS NOT NULL").fetchall()
    if not pending:
        return False
    tickets = []
    for row in pending:
        issue = json.loads(row["payload"])
        tickets.append({"host": issue["host"], "package": issue["package"], "severity": issue["severity"],
                        "cves": len({f["cve"] for f in issue["findings"]}), "url": row["url"]})
    ack = send({"kind": "daily-digest", "key": day, "test": test,
                "inventory": inventory_count, "tickets": tickets})
    if ack.get("delivered") is not True or ack.get("key") != day or not ack.get("message_id"):
        raise RuntimeError("n8n did not acknowledge the daily Telegram digest")
    db.execute("INSERT INTO daily_digests VALUES (?, ?)", (day, ack["message_id"]))
    db.executemany("UPDATE package_issues SET pending=0 WHERE issue_key=?", [(r["issue_key"],) for r in pending])
    db.commit()
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="Create/reuse one real package ticket and send a labelled test digest")
    parser.add_argument("--dry-run", action="store_true", help="Read inventory and task status without creating tasks or sending messages")
    args = parser.parse_args()
    os.umask(0o077)
    state = Path(os.environ.get("WAZUH_NOTIFY_STATE", "/var/lib/wazuh-notify"))
    state.mkdir(parents=True, exist_ok=True)
    with (state / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = sqlite3.connect(state / "delivered.sqlite3")
        initialize(db)
        records = [finding(source) for source in inventory(indexer_client())]
        groups = package_issues(records)
        present_keys = set(groups)
        url = os.environ.get("WAZUH_NOTIFY_URL", "http://10.43.8.118:5678/webhook/wazuh-vulnerabilities")
        base = url.rsplit("/", 1)[0]
        response = webhook(base + "/wazuh-ticket-status", {})
        if not isinstance(response.get("tickets"), list):
            raise RuntimeError("n8n did not return task status")
        if args.dry_run:
            print(json.dumps({"inventory": len(records), "packages": len(groups), "tasks": len(response["tickets"])}))
            return
        day = datetime.datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
        if args.pilot:
            if not groups:
                raise RuntimeError("No current package issue for pilot")
            selected = min(groups.values(), key=lambda i: (i["severity"] != "Critical", len(i["findings"]), i["issue_key"]))
            groups = {selected["issue_key"]: selected}
            day = "test:" + day
        created, refreshed = reconcile(db, groups, response["tickets"],
                                       lambda r: webhook(base + "/wazuh-ticket", r), present_keys)
        sent = digest(db, day, lambda r: webhook(url, r), len(records), test=args.pilot)
        print(json.dumps({"mode": "pilot" if args.pilot else "daily", "inventory": len(records),
                          "packages": len(groups), "created_or_recovered": created,
                          "refreshed": refreshed, "digest_sent": sent}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Never dump subprocess output, request bodies, Docker environment or tokens.
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print("Wazuh notification failed: " + detail, file=sys.stderr)
        sys.exit(1)
