#!/usr/bin/env python3
"""Validate and store a Cloudflare monitoring token without displaying it."""

import argparse
import datetime
import getpass
import hmac
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if not sys.stdin.isatty():
        sys.exit("Run this script in your terminal so the token can be entered privately.")
    root = Path(__file__).resolve().parents[1]
    session_file = Path.home() / ".vault-token"
    if not session_file.is_file():
        sys.exit("No existing OpenBao session at ~/.vault-token. Sign in locally first.")
    session = session_file.read_text().strip()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(url, headers, body=None):
        payload = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=payload, headers={
            **headers, "Content-Type": "application/json",
        })
        with opener.open(req, timeout=30) as response:
            return json.load(response)

    # Bind the temporary Kubernetes tunnel exclusively to loopback.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    forward = subprocess.Popen([
        "kubectl", "--kubeconfig", str(root / "kubeconfig"), "-n", "openbao",
        "port-forward", "--address", "127.0.0.1", "svc/openbao", f"{port}:8200",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}/v1/"
    auth = {"X-Vault-Token": session}
    try:
        for _ in range(100):
            if forward.poll() is not None:
                sys.exit("Could not start the private OpenBao connection.")
            try:
                request(base + "auth/token/lookup-self", auth)
                break
            except urllib.error.HTTPError:
                sys.exit("OpenBao session was rejected. Sign in locally first.")
            except urllib.error.URLError:
                time.sleep(0.1)
        else:
            sys.exit("Timed out connecting to OpenBao.")

        path = "apps/data/monitoring/cloudflare"
        try:
            request(base + path, auth)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
        else:
            sys.exit("Monitoring secret already exists; refusing to overwrite it.")

        token = getpass.getpass("Paste monitoring-reader token (hidden), then press Enter: ").strip()
        if not token:
            sys.exit("Empty token; nothing saved.")
        headers = {"Authorization": "Bearer " + token}
        verified = request("https://api.cloudflare.com/client/v4/user/tokens/verify", headers)
        if not verified.get("success") or verified.get("result", {}).get("status") != "active":
            sys.exit("Cloudflare did not verify an active token; nothing saved.")

        config = (root / "terraform/cloudflare/terraform.tfvars").read_text()
        match = re.search(r'^\s*cloudflare_prod_zone_id\s*=\s*"([a-f0-9]+)"', config, re.MULTILINE)
        if not match:
            sys.exit("Production Cloudflare zone ID missing from local Terraform configuration.")
        zone = match.group(1)
        day = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=1)).isoformat()
        query = ('{ viewer { zones(filter: {zoneTag: "' + zone + '"}) '
                 '{ httpRequests1dGroups(limit: 1, filter: {date: "' + day + '"}) '
                 '{ sum { requests } } } } }')
        analytics = request("https://api.cloudflare.com/client/v4/graphql", headers, {"query": query})
        if analytics.get("errors") or not analytics.get("data", {}).get("viewer", {}).get("zones"):
            sys.exit("Analytics access for miak-it.com could not be verified; nothing saved.")

        request(base + path, auth, {"options": {"cas": 0}, "data": {
            "CLOUDFLARE_API_TOKEN": token, "TOKEN_NAME": "monitoring-reader",
        }})
        saved = request(base + path, auth)["data"]["data"]["CLOUDFLARE_API_TOKEN"]
        if not hmac.compare_digest(token, saved):
            sys.exit("OpenBao write completed, but read-back verification failed.")
        print("Saved and verified: apps/monitoring/cloudflare")
        print("Key: CLOUDFLARE_API_TOKEN; token name: monitoring-reader")
        print("Cloudflare Analytics Read verified. Existing IaC token unchanged.")
    except urllib.error.HTTPError as error:
        sys.exit(f"Request failed (HTTP {error.code}); credential and response body suppressed.")
    except Exception:
        sys.exit("Operation failed; details suppressed to protect credentials. Check OpenBao before retrying.")
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=5)
        except subprocess.TimeoutExpired:
            forward.kill()
            forward.wait()


if __name__ == "__main__":
    main()
