import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import organizations
import studio
from app import Store, now


class Organizations(unittest.TestCase):
    def test_invites_isolation_sharing_and_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "org.sqlite3")
            accounts = {"alice": {"workspaces": ["Alpha"]}, "bob": {"workspaces": ["Beta"]},
                        "reviewer": {"workspaces": []}}

            def admin(actor, current_role, action, **fields):
                return organizations.admin(store, dict(action=action, **fields), actor,
                                           set(accounts[actor]["workspaces"]), current_role, accounts)

            admin("alice", "owner", "provision", name="Alpha Partners", workspace="Alpha")
            admin("bob", "owner", "provision", name="Beta Partners", workspace="Beta")
            admin("alice", "owner", "workspace", workspace="Alpha Growth")
            token = admin("alice", "owner", "invite", recipient="reviewer", role="reviewer")["token"]
            with self.assertRaises(PermissionError):
                admin("bob", "owner", "accept", token=token)
            admin("reviewer", "viewer", "accept", token=token)
            with self.assertRaises(PermissionError):
                admin("reviewer", "reviewer", "accept", token=token)
            reviewer_scope, role = organizations.scope(store, "reviewer", {"Beta"}, "owner")
            self.assertEqual((reviewer_scope, role), ({"Alpha", "Alpha Growth"}, "reviewer"))
            self.assertEqual(organizations.scope(store, "legacy", {"Alpha", "Beta"}, "owner")[0], set())
            csv = "id,customer,amount,currency,interval,start,end,kind,reported_active\nS,C,100,USD,monthly,2026-01-01,,recurring,yes\n"
            def upload(workspace):
                return store.add(dict(workspace=workspace, name="subs.csv", csv=csv, as_of="2026-10-31"))

            source, other = upload("Alpha"), upload("Beta")
            with self.assertRaises(LookupError):
                store.get(other, reviewer_scope)
            definition = studio.compile_text("Flag customer concentration above 15 percent")
            rule = studio.action(store, dict(action="create", definition=definition, library="Revenue", snapshot=source),
                                 "alice", "owner", {"Alpha", "Alpha Growth"}, now())
            studio.action(store, dict(action="approve", snapshot=source, **rule), "reviewer", role, reviewer_scope, now())
            share = dict(action="share", snapshot=source, target="Beta", library="Revenue")
            with self.assertRaises(LookupError):
                studio.action(store, share, "alice", "owner", {"Alpha", "Alpha Growth", "Beta"}, now())
            studio.action(store, dict(share, target="Alpha Growth"), "alice", "owner", reviewer_scope, now())
            self.assertIsNone(studio.catalog(store, "Alpha Growth")[0]["approved_by"])
            admin("alice", "owner", "retention", workspace="Alpha", days=30)
            organizations.expire(store, datetime.now(timezone.utc) + timedelta(days=31))
            with self.assertRaises(LookupError):
                store.get(source)
            self.assertEqual(store.get(other)["workspace"], "Beta")
            self.assertIn("delete workspace", {row["action"] for row in admin("alice", "owner", "audit")["events"]})
            store.delete_workspace("Beta", "bob", {"Beta"})
            self.assertGreater(upload("Alpha Growth"), other)

    def test_retention_and_receivables_rule_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "org.sqlite3")
            raw = "id,customer,amount,currency,interval,start,end,kind,reported_active\nS,C,100,USD,monthly,2026-01-01,,recurring,yes\n"
            ledger = {
                "invoices": "id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind\nI,C,S,,200,USD,2026-10-01,2026-10-10,recurring\n",
                "payments": "id,invoice_id,amount,currency,date\nP,I,75,USD,2026-10-05\n",
                "credit_notes": "id,invoice_id,amount,currency,date\n",
            }
            identifier = store.add(dict(workspace="Metrics", name="subs.csv", csv=raw, as_of="2026-10-31",
                                        period_start="2026-10-01", period_end="2026-11-01",
                                        sources={key: dict(name=key + ".csv", csv=value) for key, value in ledger.items()}))
            snapshot = store.get(identifier)
            for metric, expected, unit in (("nrr", "100.00", "percent"), ("grr", "100.00", "percent"),
                                           ("customer_churn", "0.00", "percent"), ("collection_rate", "37.50", "percent"),
                                           ("overdue_receivables", "125.00", "currency")):
                rule = studio.validate(dict(name=metric, description=metric, metric=metric, operator="eq",
                                           threshold=expected, unit=unit, currency="USD"))
                result = studio.evaluate(rule, snapshot["report"], snapshot["options"])
                self.assertEqual((result["observed"], result["status"]), (expected, "FAIL"))
                self.assertTrue(result["evidence_refs"])
