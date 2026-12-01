import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError

from app import Store
from crm_connector import ConnectorError, Reader, collect, pages
from crm_fixture import PROFILES, build, transport


class CRMIntegration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "crm.sqlite3")
        self.clock = datetime.now(timezone.utc)

    def test_eight_profiles_both_provider_shapes_and_financial_regression(self):
        for index, profile in enumerate(PROFILES):
            provider = "hubspot" if index % 2 == 0 else "salesforce"
            payload, entries = build(profile)
            other = "salesforce" if provider == "hubspot" else "hubspot"
            self.assertEqual(len(collect(transport(entries, other), other)), 100)
            workspace = payload["workspace"]
            self.store.crm.configure(workspace, provider, "fixture", 5, profile, self.clock)
            state = self.store.crm.sync(workspace, self.clock)
            self.assertEqual((state["state"], state["records"]), ("complete", 100))
            snapshot = self.store.get(state["snapshot"], {workspace})
            self.assertEqual(snapshot["report"]["arr"], f"{payload['reported']:.2f}")
            self.assertEqual(snapshot["report"]["reconciliation"]["crm_summary"]["linked_customers"], 50)
            before = next(item for item in snapshot["report"]["tests"] if item["code"] == "CRM-001")
            self.assertEqual(before["status"], "PASS")

    def test_event_creates_evidence_and_disconnect_stops_publication(self):
        workspace = "CRM fixture Freshworks"
        self.store.crm.configure(workspace, "hubspot", "fixture", 5, "Freshworks", self.clock)
        initial = self.store.crm.sync(workspace, self.clock)["snapshot"]
        self.assertEqual(self.store.crm.sync(workspace, self.clock)["snapshot"], initial)
        self.store.crm.update(workspace, "event")
        self.store.crm.run_due(datetime.now(timezone.utc))
        latest = self.store.crm.state(workspace)["snapshot"]
        self.assertNotEqual(latest, initial)
        snapshot = self.store.get(latest)
        self.assertEqual(snapshot["report"]["arr"], self.store.get(initial)["report"]["arr"])
        check = next(item for item in snapshot["report"]["tests"] if item["code"] == "CRM-001")
        self.assertEqual((check["status"], check["exceptions"][0]["exposure"]), ("FAIL", "50.00"))
        self.assertEqual({row["source"] for row in check["evidence_refs"]}, {"crm_records", "subscriptions"})
        self.assertIn("CRM-001", {item["code"] for item in snapshot["report"]["alerts"]})
        with self.assertRaises(LookupError):
            self.store.get(latest, {"Other client"})
        self.store.crm.update(workspace, "disconnect")
        with self.assertRaises(LookupError):
            self.store.crm.sync(workspace, self.clock)
        self.assertEqual(self.store.crm.state(workspace)["snapshot"], latest)

    def test_reject_non_advancing_cursor_and_ambiguous_account(self):
        with self.assertRaises(ConnectorError):
            pages(lambda *_: {"results": [], "paging": {"next": {"after": "1"}}}, "hubspot", "companies")
        _, entries = build("Freshworks")
        fetch = transport(entries[:1], "hubspot")

        def ambiguous(path, params):
            result = fetch(path, params)
            if path.endswith("deals"):
                result["results"][0]["associations"]["companies"]["results"].append({"id": "another"})
            return result

        deal = next(row for row in collect(ambiguous, "hubspot") if row[2] == "deal")
        self.assertEqual(deal[4], "")

    def test_revocation_and_no_external_cursor(self):
        class Revoked:
            def open(self, request, timeout):
                assert request.method == "GET"
                raise HTTPError(request.full_url, 401, "denied", {}, None)

        reader = Reader("hubspot", "synthetic-key", opener=Revoked())
        with self.assertRaises(ConnectorError) as failure:
            reader("/crm/v3/objects/companies")
        self.assertEqual(failure.exception.status, "reauthorize")
        self.assertNotIn("synthetic-key", str(failure.exception))
        with self.assertRaises(ConnectorError):
            reader("https://untrusted.invalid/api")
