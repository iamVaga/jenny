"""Synthetic provider responses backed by the supplied eight-company archive."""

import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from crm_connector import HUB_DEAL, SF_ACCOUNT, SF_DEAL

ARCHIVE = Path(__file__).with_name("JENNY-8-synthetic-companies.zip")
PROFILES = ("Freshworks", "Postman", "Notion", "Amplitude", "HubSpot", "Slack", "Calendly", "Linear")


def build(profile, changed=False, archive=ARCHIVE):
    if profile not in PROFILES:
        raise ValueError("Choose one of the eight synthetic profiles.")
    folder = profile + "-synthetic/"
    with ZipFile(archive) as data:
        expected = json.loads(data.read(folder + "EXPECTED_RESULTS.json"))[0]
        path = folder + "snapshot-1/"
        evidence = list(csv.DictReader(io.StringIO(data.read(path + "CRM_REFERENCE_ONLY.csv").decode())))
        contracts = {row["id"]: row for row in csv.DictReader(io.StringIO(data.read(path + "contracts.csv").decode()))}
        sources = {kind: dict(name=f"synthetic-{kind}.csv", csv=data.read(path + kind + ".csv").decode())
                   for kind in ("customers", "contracts", "invoices", "payments", "refunds", "credit_notes", "bank_transactions")}
        payload = dict(workspace=f"CRM fixture {profile}", name="synthetic-subscriptions.csv",
                       csv=data.read(path + "subscriptions.csv").decode(), sources=sources,
                       as_of=expected["as_of"], period_start=expected["period_start"],
                       period_end=expected["period_end_exclusive"], reported=expected["reported_arr"])
    entries = []
    for index, entry in enumerate(evidence):
        contract = contracts[entry["contract_id"]]
        version = "2026-01-25T12:00:00Z" if changed and index == 0 else "2026-01-20T12:00:00Z"
        price = str(int(contract["amount"]) + 50) if changed and index == 0 else contract["amount"]
        values = [entry["currency"], entry["subscription_id"], entry["contract_id"], "confirmed", price, "",
                  contract["interval"], contract["start"], "none"]
        entries.append((entry, version, values))
    return payload, entries


def transport(entries, provider):
    if provider == "hubspot":
        accounts = [dict(id=row["crm_account_id"], updatedAt=stamp,
                         properties={"jenny_billing_customer_id": row["customer_id"]}) for row, stamp, _ in entries]
        deals = [dict(id="deal-" + row["contract_id"], updatedAt=stamp,
                      properties=dict(zip(HUB_DEAL, ["closedwon", "true", *values])),
                      associations={"companies": {"results": [{"id": row["crm_account_id"]}]}})
                 for row, stamp, values in entries]
        def fetch(path, parameters):
            records = accounts if path.endswith("companies") else deals
            index = int(parameters.get("after", 0))
            page = {"results": records[index:index + 20]}
            if index + 20 < len(records):
                page["paging"] = {"next": {"after": str(index + 20)}}
            return page
    else:
        accounts = [dict(zip(SF_ACCOUNT, [row["crm_account_id"], stamp, row["customer_id"]]))
                    for row, stamp, _ in entries]
        deals = [dict(zip(SF_DEAL, ["deal-" + row["contract_id"], row["crm_account_id"], True, stamp, *values]))
                 for row, stamp, values in entries]
        def fetch(path, parameters):
            if parameters:
                kind, index = ("accounts" if parameters["q"].endswith("Account") else "deals"), 0
            else:
                kind, position = path.rsplit("/", 1)[-1].split("-")
                index = int(position)
            records = accounts if kind == "accounts" else deals
            done = index + 20 >= len(records)
            return dict(records=records[index:index + 20], done=done,
                        nextRecordsUrl=None if done else f"/services/data/v61.0/query/{kind}-{index + 20}")
    return fetch
