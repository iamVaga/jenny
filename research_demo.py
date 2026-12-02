"""Seed and evaluate fictional Research Lab profiles in a local SQLite file."""
import argparse
import json
from zipfile import ZipFile

from app import Store
from crm_fixture import ARCHIVE
from research import investigate

CASES = (
    ("Postman", "Is the reported ARR accurate?", "FIN-001", "CONTRADICTED", "486000.00"),
    ("Notion", "Which customers create concentration risk?", "FIN-013", "CONTRADICTED", None),
    ("Linear", "Is the reported ARR accurate?", "FIN-001", "SUPPORTED", "330000.00"),
    ("Missing evidence", "Is the reported ARR accurate?", "FIN-001", "INSUFFICIENT_EVIDENCE", None),
)


def seed(store):
    result = {}
    with ZipFile(ARCHIVE) as archive:
        for profile, *_ in CASES:
            fixture = "Linear" if profile == "Missing evidence" else profile
            folder = fixture + "-synthetic/"
            snapshots = json.loads(archive.read(folder + "EXPECTED_RESULTS.json"))
            for index in (0, 1):
                options = snapshots[index]
                path = folder + f"snapshot-{index + 1}/"
                sources = {kind: dict(name=path + kind + ".csv", csv=archive.read(path + kind + ".csv").decode())
                           for kind in ("customers", "contracts", "invoices", "payments", "refunds",
                                        "credit_notes", "bank_transactions")}
                result[profile] = store.add(dict(workspace="Synthetic " + profile, name=path + "subscriptions.csv",
                                                csv=archive.read(path + "subscriptions.csv").decode(), sources=sources,
                                                as_of=options["as_of"], period_start=options["period_start"],
                                                period_end=options["period_end_exclusive"],
                                                reported=None if profile == "Missing evidence" else options["reported_arr"]))
    return result


def evaluate(store, snapshots):
    output = []
    for profile, question, code, expected, observed in CASES:
        run = investigate(store, {"snapshot": snapshots[profile], "question": question}, {"Synthetic " + profile})
        claim = next(c for c in run["claims"] if c["code"] == code)
        assert claim["status"] == expected, (profile, claim["status"])
        if observed is not None:
            assert claim["observed"] == observed, (profile, claim["observed"])
        refs = [citation for c in run["claims"] for citation in c["citations"]]
        authorized = {"Synthetic " + profile}
        valid = sum(store.evidence_at(run["snapshot"], ref["key"], 0, authorized)["node"]["label"] == ref["label"]
                    for ref in refs)
        assert valid == len(refs)
        output.append(dict(profile=profile, status=claim["status"], observed=claim["observed"],
                           calls=len(run["events"]), milliseconds=run["elapsed_ms"],
                           valid_citations=valid, citations=len(refs)))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="invariant-demo.sqlite3")
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    store = Store(args.db)
    snapshots = seed(store)
    print(json.dumps(evaluate(store, snapshots) if args.evaluate else snapshots, indent=2))
