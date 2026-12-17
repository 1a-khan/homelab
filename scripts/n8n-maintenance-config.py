#!/usr/bin/env python3
"""Edit n8n desired state for a coordinated GitOps update; never call the cluster."""

import argparse
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["stop", "main", "all"], required=True)
    parser.add_argument("--version", help="Pinned release such as 2.50.14; no latest/beta tags")
    parser.add_argument("--manifest", type=Path, default=Path(__file__).resolve().parents[1] / "kubernetes/apps/n8n/n8n.yml")
    args = parser.parse_args()
    if args.version and not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("Version must be an explicit major.minor.patch release.")
    documents = args.manifest.read_text().split("\n---\n")
    expected = {"n8n", "n8n-worker", "n8n-task-runners"}
    seen = set()
    for index, document in enumerate(documents):
        if not re.search(r"(?m)^kind: Deployment$", document):
            continue
        name = re.search(r"(?m)^  name: (\S+)$", document)
        if not name or name.group(1) not in expected:
            continue
        name = name.group(1)
        if name in seen:
            parser.error("Duplicate n8n Deployment; no file written.")
        seen.add(name)
        replicas = int(args.mode == "all" or (args.mode == "main" and name == "n8n"))
        document, count = re.subn(r"(?m)^  replicas: \d+$", f"  replicas: {replicas}", document)
        if count != 1:
            parser.error("Unexpected replica layout; no file written.")
        if args.version:
            document, count = re.subn(r"(?m)^(\s+image: n8nio/(?:n8n|runners):)[^\s]+$", lambda match: match.group(1) + args.version, document)
            if count != 1:
                parser.error("Unexpected image layout; no file written.")
        documents[index] = document
    if seen != expected:
        parser.error("Expected three n8n Deployments; no file written.")
    args.manifest.write_text("\n---\n".join(documents))
    print(f"Updated desired state only: {args.manifest}; mode={args.mode}")
    print("Review and commit the diff, run the secret check, then push and wait for Argo CD.")


if __name__ == "__main__":
    main()
