"""Plan and generate local CRM sandbox payloads; has no network write path."""

import argparse
import hashlib
import json
from pathlib import Path

from crm_connector import collect
from crm_fixture import PROFILES, build, transport


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("hubspot", "salesforce"), required=True)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--target", choices=("local-fixture",), default="local-fixture")
    parser.add_argument("--approve")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    billing, entries = build(args.profile)
    crm = collect(transport(entries, args.provider), args.provider)
    plan = dict(synthetic=True, target=args.target, provider=args.provider, profile=args.profile, billing=billing, crm=crm)
    payload = json.dumps(plan, sort_keys=True, indent=2).encode()
    digest = hashlib.sha256(payload).hexdigest()
    if args.approve is None:
        print(json.dumps(dict(dry_run=True, target=args.target, synthetic=True,
                              crm_records=len(crm), approval_digest=digest), indent=2))
        return
    if args.approve != digest or not args.output:
        parser.error("Approval must match the current dry-run digest and specify a new output file.")
    with args.output.open("xb") as file:
        file.write(payload)
    print(f"Synthetic local seed written with {len(crm)} CRM records.")


if __name__ == "__main__":
    main()
