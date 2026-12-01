import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError

from app import Store
from stripe_fixture import fixture_transport
from stripe_monitor import FIXTURE_WORKSPACE, StripeMonitor
from stripe_readonly import Incomplete, StripeReader, collect


class StripeWorkflow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "stripe.sqlite3")
        self.clock = datetime.now(timezone.utc)

    def test_scheduled_fixture_event_updates_findings_once(self):
        monitor = self.store.stripe
        monitor.configure(FIXTURE_WORKSPACE, "fixture", 5, "6800", self.clock)
        monitor.run_due(self.clock)
        baseline = monitor.state(FIXTURE_WORKSPACE, self.clock)
        self.assertEqual(baseline["status"], "complete")
        self.assertEqual(self.store.get(baseline["snapshot"])["report"]["arr"], "6000.00")
        monitor.queue_fixture(FIXTURE_WORKSPACE)
        monitor.run_due(self.clock + timedelta(seconds=10))
        changed = monitor.state(FIXTURE_WORKSPACE, self.clock)
        self.assertNotEqual(changed["snapshot"], baseline["snapshot"])
        saved = self.store.get(changed["snapshot"])["report"]
        test = next(item for item in saved["tests"] if item["code"] == "STRIPE-001")
        self.assertEqual(test["status"], "FAIL")
        self.assertEqual(test["exceptions"][0]["exposure"], "2.00")
        self.assertTrue(any(item["code"] == "STRIPE-001" for item in saved["alerts"]))
        self.assertEqual(monitor.sync(FIXTURE_WORKSPACE, self.clock)["snapshot"], changed["snapshot"])
        self.assertEqual(len(self.store.history()), 2)
        self.assertEqual(monitor.state(FIXTURE_WORKSPACE, self.clock + timedelta(hours=3))["status"], "stale")

    def test_partial_preserves_completed_snapshot_and_checkpoint(self):
        fetch = fixture_transport()
        calls = []

        def transport(kind, params):
            calls.append((kind, params))
            return fetch(kind, params)

        monitor = StripeMonitor(self.store, live_workspace="Sandbox", transport=transport)
        clock = datetime(2026, 11, 30, 20, tzinfo=timezone.utc)
        monitor.configure("Sandbox", "sandbox", 10, "6000", clock)
        complete = monitor.sync("Sandbox", clock)
        checkpoint = monitor.connection("Sandbox")["checkpoint"]
        self.assertEqual(complete["status"], "complete")
        self.assertTrue(any("starting_after" in params for _, params in calls))
        monitor.sync("Sandbox", clock + timedelta(minutes=1))
        self.assertTrue(any("created[gte]" in params for kind, params in calls if kind == "balance_transactions"))

        def broken(kind, params):
            return dict(data=[], has_more=True) if kind == "subscriptions" else fetch(kind, params)

        monitor.transport = broken
        partial = monitor.sync("Sandbox", clock + timedelta(minutes=2))
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["snapshot"], complete["snapshot"])
        self.assertEqual(monitor.connection("Sandbox")["checkpoint"], checkpoint + 60)
        self.assertEqual(len(self.store.history()), 1)

    def test_bounded_get_retry_and_live_rejection(self):
        class Opener:
            attempts = []

            def open(self, request, timeout):
                self.attempts.append(request)
                raise HTTPError(request.full_url, 429, "limited", {"Retry-After": "3"}, None)

        opener, pauses = Opener(), []
        with self.assertRaisesRegex(RuntimeError, "retry budget"):
            StripeReader("rk_test_fixture", opener=opener, pause=pauses.append)("customers", {"limit": 100})
        self.assertEqual(pauses, [3, 3, 4])
        self.assertTrue(all(request.method == "GET" for request in opener.attempts))
        with self.assertRaises(ValueError):
            StripeReader("rk_live_rejected")
        with self.assertRaises(Incomplete):
            collect(lambda *_: {"data": [{"id": "in_1", "livemode": True}], "has_more": False}, "invoices")
