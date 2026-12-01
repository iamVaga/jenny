import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app import Store
import operations
from stripe_monitor import FIXTURE_WORKSPACE


class Phase5(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "jenny.sqlite3")

    def fixture_snapshot(self):
        clock = datetime.now(timezone.utc)
        self.store.stripe.configure(FIXTURE_WORKSPACE, "fixture", 5, "6800", clock)
        return self.store.stripe.sync(FIXTURE_WORKSPACE, clock)["snapshot"]

    def test_consent_evidence_and_revoke(self):
        identifier = self.fixture_snapshot()
        payload = dict(snapshot=identifier, provider="fixture", code="FIN-001", authorize=True,
                       evidence=["subscriptions:2"])
        with self.assertRaisesRegex(ValueError, "consent"):
            self.store.ai_investigation(payload)
        self.store.ai_permission(identifier, "fixture", "analyst", True)
        self.assertEqual(self.store.ai_investigation(dict(payload, evidence=["customers:99"]))["mode"],
                         "deterministic")
        result = self.store.ai_investigation(payload)
        self.assertEqual(result["supporting"], ["subscriptions:2"])
        self.assertEqual(result["verified_discrepancy"]["observed"], "6000.00")
        self.assertEqual(result["mode"], "synthetic fixture draft")
        with self.assertRaises(LookupError):
            self.store.ai_investigation(payload, {"Other"})
        self.store.ai_permission(identifier, "fixture", "analyst", False)
        with self.assertRaisesRegex(ValueError, "consent"):
            self.store.ai_investigation(payload)

    def test_mapping_version_reuse_recompute_and_reverse(self):
        first = self.store.add(dict(
            workspace="Review", name="subscriptions.csv", as_of="2026-10-31",
            period_start="2026-10-01", period_end="2026-11-01",
            csv="id,customer,amount,currency,interval,start,end,kind,reported_active\n"
                "S1,A,100,USD,monthly,2026-10-01,,recurring,yes\n"
                "S2,B,100,USD,monthly,2026-10-01,,recurring,yes\n",
            sources={"customers": {"name": "customers.csv", "csv": "id,name\nA,Acme Inc\nB,Acme Ltd\n"}}
        ))
        payload = dict(snapshot=first, line=2, candidate=3, action="approve", reason="Same signed master identifier.")
        second = self.store.decide_identity(payload, "reviewer", {"Review"})
        self.assertEqual(self.store.get(first)["report"]["concentration"], "50.00")
        self.assertEqual(self.store.get(second)["report"]["concentration"], "100.00")
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.store.decide_identity(dict(payload, snapshot=second), "reviewer", {"Review"})
        third = self.store.attach_source(second, "customers", dict(
            name="revision.csv", csv="id,name\nA,Acme Inc\nB,Acme Ltd\n"))
        self.assertEqual(self.store.get(third)["report"]["concentration"], "100.00")
        approval = self.store.identity_history(third)["history"][0]
        final = self.store.decide_identity(dict(snapshot=third, mapping=approval["id"], action="reverse",
                                               reason="Reviewed replacement master list."), "reviewer", {"Review"})
        self.assertEqual(self.store.get(final)["report"]["concentration"], "50.00")
        self.assertEqual(self.store.identity_history(final)["active"], {})

    def test_workspace_deletion_and_opt_in_operational_data(self):
        with closing(self.store.connect()) as db, db:
            operations.configure(db, FIXTURE_WORKSPACE, True, 30)
        snapshot = self.fixture_snapshot()
        self.store.ai_permission(snapshot, "fixture", "owner", True)
        self.store.evidence_at(snapshot, "metric:arr", 0)
        with closing(self.store.connect()) as db, db:
            data = operations.stats(db, FIXTURE_WORKSPACE)
            self.assertIn("sync_complete", {row["kind"] for row in data["metrics"]})
            operations.configure(db, FIXTURE_WORKSPACE, False, 30)
            self.assertEqual(operations.stats(db, FIXTURE_WORKSPACE)["metrics"], [])
        with self.assertRaises(LookupError):
            self.store.delete_workspace(FIXTURE_WORKSPACE, "owner", {"Other"})
        self.store.delete_workspace(FIXTURE_WORKSPACE, "owner", {FIXTURE_WORKSPACE})
        with self.assertRaises(LookupError):
            self.store.get(snapshot)
        self.assertEqual(self.store.stripe.state(FIXTURE_WORKSPACE, datetime.now(timezone.utc))["status"],
                         "unconfigured")
        with self.assertRaises(LookupError):
            self.fixture_snapshot()
