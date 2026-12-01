import base64
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from access import Access, password_hash
from app import Handler, ROOT, Store, ThreadingHTTPServer, spreadsheet_cell
from benchmark import fixture
from engine import parse
from intelligence import revenue_intelligence


class Phase2(unittest.TestCase):
    def small(self):
        return dict(workspace="Alpha", name="subscriptions.csv", csv=(ROOT / "demo-a.csv").read_text(),
                    as_of="2026-10-31", period_start="2026-10-01", period_end="2026-11-01", reported="54000",
                    concentration="60")

    def test_independent_source_revision_and_monitoring(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3")
            payload = self.small()
            baseline = store.add(payload)
            revised = store.attach_source(baseline, "customers",
                                          dict(name="customers.csv", csv="id,name\nOak,Oak Company\n"))
            self.assertEqual(store.get(revised)["sources"]["customers"]["rows"][0]["line"], 2)
            self.assertEqual(store.get(baseline)["sources"], {})
            with self.assertRaisesRegex(ValueError, "latest"):
                store.attach_source(baseline, "customers", dict(name="other.csv", csv="id,name\nA,Acme\n"))
            store.schedule(revised, 1)
            clock = datetime.now(timezone.utc)
            store.run_due(clock)
            store.run_due(clock + timedelta(minutes=2))
            latest = store.get(revised)["scheduled_runs"]
            self.assertEqual([run["data_changed"] for run in latest], [0, 1])
            self.assertEqual(latest[0]["status"], "matched_saved_results")

    def test_new_resolved_reopened_and_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3")
            payload = self.small()
            wrong = dict(payload, reported="52000")
            first = store.add(wrong)
            second = store.add(payload)
            third = store.add(wrong)
            self.assertEqual(store.add(wrong), third)
            alerts = [store.get(snapshot)["report"]["alerts"][0] for snapshot in (first, second, third)]
            self.assertEqual([alert["event"] for alert in alerts], ["new", "resolved", "reopened"])
            self.assertEqual(len({alert["id"] for alert in alerts}), 1)

    def test_authenticated_http_scope_and_csv_safety(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = Store(path / "test.sqlite3")
            private = store.add(dict(self.small(), workspace="Beta"))
            mine = store.add(self.small())
            accounts = path / "users.json"
            accounts.write_text(json.dumps({"alice": {"password_hash": password_hash("local-test"),
                                                       "workspaces": ["Alpha"]}}), encoding="utf-8")
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.store = store
            server.access = Access(accounts)
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                def request(route, data=None, authenticated=True):
                    headers = {"Content-Type": "application/json"}
                    if authenticated:
                        headers["Authorization"] = "Basic " + base64.b64encode(b"alice:local-test").decode()
                    payload = None if data is None else json.dumps(data).encode()
                    with urlopen(Request(f"http://127.0.0.1:{server.server_port}/api/v1/{route}",
                                         data=payload, headers=headers), timeout=5) as response:
                        return response.read()

                self.assertEqual([row["id"] for row in json.loads(request("snapshots"))], [mine])
                for route, body, authenticated, code in (
                    ("snapshots", None, False, 401),
                    (f"snapshots/{private}", None, True, 404),
                    (f"snapshots/{private}/report.json", None, True, 404),
                    ("scenarios", {"snapshot": private}, True, 404),
                    ("schedule", {"snapshot": private, "minutes": 1}, True, 404),
                    ("snapshots", dict(self.small(), workspace="Beta"), True, 404),
                    ("source-preview", dict(kind="customers", name="bad.csv", csv="id,name\nA\n"), True, 400),
                ):
                    with self.assertRaises(HTTPError) as error:
                        request(route, body, authenticated)
                    self.assertEqual(error.exception.code, code)
                dangerous = ("=1+1", " +1", "-1", "@SUM(1)", "\tcommand", "\ntext")
                self.assertTrue(all(spreadsheet_cell(value).startswith("'") for value in dangerous))
                self.assertEqual(spreadsheet_cell("FIN-001"), "FIN-001")
            finally:
                server.shutdown()
                worker.join()
                server.server_close()

    def test_bridge_and_retention(self):
        header = "id,customer,amount,currency,interval,start,end,kind,reported_active\n"
        rows = [
            ("a", "A", 10, "2025-01-01", "2025-02-01"),
            ("a2", "A", 20, "2025-02-01", ""),
            ("b", "B", 30, "2025-01-01", "2025-02-01"),
            ("b2", "B", 15, "2025-02-01", ""),
            ("c", "C", 20, "2025-01-01", "2025-02-01"),
            ("d", "D", 40, "2025-02-01", ""),
            ("e", "E", 15, "2024-12-01", "2025-01-01"),
            ("e2", "E", 25, "2025-02-01", ""),
        ]
        csv = header + "".join(f"{i},{c},{v},USD,monthly,{s},{e},recurring,no\n" for i, c, v, s, e in rows)
        metrics = revenue_intelligence(parse(csv.encode()), "2025-02-01", "2025-02-28")
        self.assertEqual(metrics["opening_mrr"], "60.00")
        self.assertEqual(metrics["closing_mrr"], "100.00")
        self.assertEqual(metrics["movement"], dict(new="40.00", expansion="10.00", contraction="15.00",
                                                    churned="20.00", reactivation="25.00"))
        self.assertEqual(metrics["customer_churn"], "33.33")
        self.assertEqual(metrics["revenue_churn"], "58.33")
        self.assertEqual(metrics["nrr"], "58.33")
        self.assertEqual(metrics["grr"], "41.67")
        self.assertEqual(metrics["cohorts"][1]["retention"], "66.67")

    def test_cross_source_benchmark_fixture(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3")
            payload, size = fixture(True)
            self.assertGreater(size, 10000)
            snapshot = store.get(store.add(payload))
            tests = {test["code"]: test for test in snapshot["report"]["tests"]}
            for code in ("FIN-016", "FIN-017", "FIN-021", "FIN-022", "FIN-024"):
                self.assertEqual(tests[code]["status"], "FAIL")
                self.assertGreater(tests[code]["evidence_refs"][0]["line"], 1)
            self.assertEqual(tests["FIN-018"]["status"], "INSUFFICIENT_EVIDENCE")
            self.assertEqual(tests["FIN-025"]["status"], "PASS")
            self.assertEqual(tests["FIN-032"]["status"], "PASS")
            self.assertIsNone(snapshot["report"]["reconciliation"]["outstanding"])
            with self.assertRaisesRegex(ValueError, "precedes"):
                store.add(dict(payload, as_of="2025-12-30"))

    def test_synthetic_demo_http_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.store = Store(Path(directory) / "test.sqlite3")
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/api/v1"
                for variant, alerts in (("baseline", 0), ("revision", 5)):
                    request = Request(f"{url}/synthetic", data=json.dumps({"variant": variant}).encode(),
                                      headers={"Content-Type": "application/json"})
                    with urlopen(request, timeout=10) as response:
                        snapshot = json.load(response)["id"]
                    with urlopen(f"{url}/snapshots/{snapshot}", timeout=10) as response:
                        report = json.load(response)["report"]
                    self.assertEqual(report["arr"], "601248.00")
                    self.assertEqual(len(report["tests"]), 20)
                    self.assertEqual(len(report["alerts"]), alerts)
            finally:
                server.shutdown()
                worker.join()
                server.server_close()

    def test_missing_source_and_malformed_csv(self):
        from reconciliation import parse_source, reconcile
        from decimal import Decimal

        with self.assertRaisesRegex(ValueError, "Wrong column count"):
            parse_source("customers", b"id,name\nA,Acme,extra\n", "customers.csv")
        invoices = parse_source("invoices",
                                b"id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind\n"
                                b"I,C,S,K,20,USD,2025-12-02,2025-12-31,recurring\n", "invoices.csv")
        empty = {"name": "empty.csv", "sha256": "empty", "rows": []}
        dates = ("2025-12-01", "2026-01-01", "2025-12-30", "USD", Decimal("0.01"))
        result = reconcile({"invoices": invoices}, *dates)
        self.assertIsNone(result["outstanding"])
        result = reconcile({"invoices": invoices, "payments": empty, "credit_notes": empty}, *dates)
        self.assertEqual(result["outstanding"], "20.00")
        test = next(test for test in result["tests"] if test["code"] == "FIN-018")
        self.assertEqual(test["exceptions"][0]["status"], "TIMING")
