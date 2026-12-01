import tempfile
import unittest
from pathlib import Path

from app import Store
from reconciliation import parse_source
import test_phase2


class Phase3(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "phase3.sqlite3")
        self.payload = test_phase2.Phase2().small()

    def test_allocations_and_net_deposit(self):
        contents = {
            "invoices": "id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind\n"
                        "I1,Oak,S01,,100,USD,2026-10-01,2026-10-31,recurring\n"
                        "I2,Oak,S01,,50,USD,2026-10-01,2026-10-31,recurring\n",
            "payments": "id,invoice_id,amount,currency,date\nP1,,120,USD,2026-10-02\nP2,I2,20,USD,2026-10-03\n",
            "credit_notes": "id,invoice_id,amount,currency,date\nC1,I2,10,USD,2026-10-02\n",
            "payment_allocations": "id,payment_id,invoice_id,amount,currency,date\n"
                                   "A1,P1,I1,100,USD,2026-10-02\nA2,P1,I2,20,USD,2026-10-02\n",
            "bank_transactions": "id,payment_id,amount,currency,date\nB1,,136,USD,2026-10-04\n",
            "deposit_allocations": "id,deposit_id,payment_id,amount,fee,currency,date\n"
                                   "D1,B1,P1,120,3,USD,2026-10-04\nD2,B1,P2,20,1,USD,2026-10-04\n",
        }
        self.payload["sources"] = {kind: dict(name=f"{kind}.csv", csv=csv) for kind, csv in contents.items()}
        baseline = self.store.add(self.payload)
        report = self.store.get(baseline)["report"]
        self.assertEqual(report["reconciliation"]["outstanding"], "0.00")
        self.assertEqual(report["reconciliation"]["collection_rate"], "93.33")
        checks = {test["code"]: test for test in report["tests"]}
        self.assertEqual(checks["FIN-022"]["status"], "PASS")
        revised = self.store.attach_source(baseline, "bank_transactions", dict(
            name="bank.csv", csv=contents["bank_transactions"].replace("136", "130")))
        report = self.store.get(revised)["report"]
        bank = next(test for test in report["tests"] if test["code"] == "FIN-022")
        self.assertEqual(bank["status"], "FAIL")
        self.assertEqual([item["exposure"] for item in bank["exceptions"]], ["6.00", None])
        finding = "finding:" + bank["exceptions"][0]["id"]
        page = self.store.evidence_at(revised, finding, 0)
        self.assertIn("bank_transactions:2", page["nodes"])
        self.store.analyst_event(dict(snapshot=revised, target=finding, action="confirmed",
                                      note="Compared the payout statement."), "analyst", {"Alpha"})
        self.assertEqual(self.store.evidence_at(revised, finding, 0)["events"][0]["actor"], "analyst")
        with self.assertRaises(LookupError):
            self.store.evidence_at(revised, finding, 0, {"Beta"})

    def test_amendment_proration_and_claims(self):
        invoices = "id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind,service_start,service_end\n"
        invoices += "I1,Oak,S01,K1,150,USD,2026-10-02,2026-10-31,recurring,2026-10-01,2026-10-31\n"
        contracts = "id,customer,subscription_id,amount,currency,interval,start,end\n"
        contracts += "K1,Oak,S01,100,USD,monthly,2026-10-01,2026-10-16\n"
        contracts += "K2,Oak,S01,200,USD,monthly,2026-10-16,\n"
        claims = "id,metric,subject,value\nM,mrr,workspace,4444\n"
        self.payload["sources"] = {kind: dict(name=f"{kind}.csv", csv=csv) for kind, csv in
                                   (("invoices", invoices), ("contracts", contracts), ("financial_claims", claims))}
        snapshot = self.store.add(self.payload)
        report = self.store.get(snapshot)["report"]
        checks = {check["code"]: check for check in report["tests"]}
        self.assertTrue(all(f"FIN-{code:03}" in checks for code in range(1, 31)))
        self.assertEqual(checks["FIN-024"]["status"], "PASS")
        self.assertEqual(checks["FIN-002"]["status"], "FAIL")
        self.assertEqual(checks["FIN-002"]["observed"], "4500.00")
        neighborhood = self.store.evidence_at(snapshot, "metric:arr", 0)
        row = next(key for key, item in neighborhood["nodes"].items() if item["label"] == "S01")
        self.assertIn("contracts:2", self.store.evidence_at(snapshot, row, 0)["nodes"])

    def test_identity_candidate_kept_out_of_financial_merge(self):
        base = self.store.add(self.payload)
        revised = self.store.attach_source(base, "customers", dict(
            name="customers.csv", csv="id,name,email\nOak,Oak LLC,a@oak.example\nX,Oak Ltd,b@oak.example\n"))
        page = self.store.evidence_at(revised, "customers:2", 0)
        self.assertEqual(page["candidates"][0]["name_similarity"], 1)
        self.assertTrue(page["candidates"][0]["same_email_domain"])
        self.store.analyst_event(dict(snapshot=revised, target="customers:2", action="approve identity",
                                      candidate=3, note="Checked corporate identifiers."), "analyst")
        self.assertEqual(self.store.evidence_at(revised, "customers:2", 0)["events"][0]["action"], "approve identity")
        self.assertEqual(self.store.get(revised)["report"]["arr"], "54000.00")

    def test_malformed_fee_rejected(self):
        with self.assertRaisesRegex(ValueError, "fee"):
            parse_source("deposit_allocations",
                         b"id,deposit_id,payment_id,amount,fee,currency,date\nA,B,P,10,11,USD,2026-10-01\n",
                         "bank.csv")

    def test_due_diligence_revision_and_scheduled_check(self):
        self.payload.update(reported="60000", extended_checks=True)
        snapshot = self.store.add(self.payload)
        self.assertEqual(self.store.evidence_at(snapshot, "test:FIN-001", 0)["node"]["status"], "FAIL")
        self.store.analyst_event(dict(snapshot=snapshot, target="test:FIN-001", action="annotate",
                                      note="Reviewed active rows against reported ARR."), "reviewer")
        self.store.add_thesis(dict(snapshot=snapshot, metric="concentration", threshold="40"), "reviewer")
        revised = self.store.add(dict(self.payload, reported="54000"))
        report = self.store.get(revised)["report"]
        self.assertTrue(any(item["code"] == "FIN-001" and item["event"] == "resolved" for item in report["alerts"]))
        self.assertEqual(self.store.thesis_history(revised)[0]["latest"]["status"], "FAIL")
        self.store.schedule(revised, 1)
        self.store.run_due()
        self.assertEqual(self.store.get(revised)["scheduled_runs"][0]["status"], "matched_saved_results")

    def test_investigation_rejects_invented_evidence(self):
        from investigation import summarize

        snapshot = self.store.get(self.store.add(self.payload))
        summary = summarize(snapshot, "FIN-001")
        self.assertEqual(summary["mode"], "deterministic")
        draft = {key: value for key, value in summary.items() if key != "mode"}
        draft["evidence_ids"] = ["subscription:does-not-exist"]
        self.assertEqual(summarize(snapshot, "FIN-001", lambda _: draft)["mode"], "deterministic")
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            summarize(snapshot, "FIN-001", lambda _: draft, authorized=True)

    def test_reports_use_persisted_data_and_literal_workbook_cells(self):
        from io import BytesIO
        import importlib.util

        if not all(importlib.util.find_spec(name) for name in ("reportlab", "openpyxl")):
            self.skipTest("Optional reporting packages are unavailable")
        from openpyxl import load_workbook
        import analyst_reports

        snapshot = self.store.get(self.store.add(dict(self.payload, workspace="=1+1")))
        workbook = load_workbook(BytesIO(analyst_reports.xlsx(snapshot, [])))
        self.assertEqual(workbook.active["B1"].value, "=1+1")
        self.assertEqual(workbook.active["B1"].data_type, "s")
        self.assertTrue(analyst_reports.pdf(snapshot, []).startswith(b"%PDF"))

    def test_viewer_and_workspace_scope_at_phase3_endpoints(self):
        import base64
        import json
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        from access import Access, password_hash
        from app import Handler, ThreadingHTTPServer

        visible = self.store.add(self.payload)
        restricted = self.store.add(dict(self.payload, workspace="Restricted"))
        accounts = Path(self.store.path).with_suffix(".json")
        accounts.write_text(json.dumps({"viewer": {"password_hash": password_hash("demo-test-only"),
                                                  "workspaces": ["Alpha"], "role": "viewer"}}))
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.store, server.access = self.store, Access(accounts)
        with server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                host = f"http://127.0.0.1:{server.server_port}/api/v1"
                auth = "Basic " + base64.b64encode(b"viewer:demo-test-only").decode()
                for route in ("evidence", "thesis", "investigation", "report.pdf", "report.xlsx"):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(f"{host}/snapshots/{restricted}/{route}", headers={"Authorization": auth}))
                    self.assertEqual(error.exception.code, 404)
                with urlopen(Request(f"{host}/snapshots/{visible}/evidence", headers={"Authorization": auth})) as reply:
                    self.assertEqual(json.load(reply)["node"]["kind"], "metric")
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(f"{host}/analyst-events", data=b"{}", headers={
                        "Authorization": auth, "Content-Type": "application/json"
                    }))
                self.assertEqual(error.exception.code, 403)
            finally:
                server.shutdown()
                worker.join()
