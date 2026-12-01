import base64
import io
import tempfile
import unittest
from pathlib import Path

import ingestion
from app import Store


def document(name, raw, **options):
    return dict(options, name=name, content=base64.b64encode(raw).decode())


class GuidedImport(unittest.TestCase):
    def test_xlsx_sheet_mapping_and_persisted_evidence(self):
        from openpyxl import Workbook
        from datetime import date

        book = Workbook()
        book.active.title = "Readme"
        book.active.append(["Instructions"])
        sheet = book.create_sheet("Oct subscriptions")
        sheet.append(["Sub ID", "Client", "Charge", "CCY", "Cadence", "Start", "End", "Class", "Active"])
        sheet.append(["S1", "A", "$1,200.50", "USD", "monthly", date(2026, 10, 1), None, "recurring", "yes"])
        output = io.BytesIO()
        book.save(output)
        upload = document("ledger.xlsx", output.getvalue(), worksheet=sheet.title, mapping=dict(zip(
            ingestion.FIELDS, ["Sub ID", "Client", "Charge", "CCY", "Cadence", "Start", "End", "Class", "Active"])))
        self.assertEqual(ingestion.inspect(upload)["worksheets"], ["Readme", sheet.title])
        preview = ingestion.normalize("subscriptions", upload)["preview"]
        self.assertEqual(preview["sample"][0]["original"]["cells"]["amount"], "C2")
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "jenny.sqlite3")
            payload = dict(workspace="Pilot", as_of="2026-10-31", period_start="2026-10-01",
                           period_end="2026-11-01", documents={"subscriptions": upload}, approvals={"subscriptions": "bad"})
            with self.assertRaisesRegex(ValueError, "Preview expired"):
                store.guided_import(payload)
            self.assertEqual(store.history(), [])
            payload["approvals"]["subscriptions"] = preview["digest"]
            identifier = store.guided_import(payload)
            self.assertEqual(store.guided_import(payload), identifier)
            snapshot = store.get(identifier)
            self.assertEqual(snapshot["report"]["arr"], "14406.00")
            origin = snapshot["report"]["tests"][-1]["evidence_refs"][0]["original"] if (
                snapshot["report"]["tests"][-1]["evidence_refs"]
            ) else store.evidence_at(identifier, "subscriptions:2", 0)["node"]["original"]
            self.assertEqual(origin["worksheet"], sheet.title)
            revised = store.attach_source(identifier, "customers", dict(name="customers.csv", csv="id,name\nA,Acme\n"))
            self.assertEqual(store.get(revised)["rows"][0]["original"]["cells"]["amount"], "C2")

    def test_localized_credit_duplicate_and_missing_id(self):
        raw = 'id,invoice_id,amount,currency,date\nC,I,"(€1.110,50)",EUR,30/10/2026\nC,I,10,EUR,30/10/2026\n'
        upload = document("credits.csv", raw.encode(), date_format="dmy", number_format="comma",
                          negative_magnitudes=True)
        preview = ingestion.normalize("credit_notes", upload)["preview"]
        self.assertEqual(preview["duplicate_ids"], 1)
        self.assertEqual(preview["sample"][0]["amount"], "1110.50")
        raw = raw.replace("C,I", ",I", 1)
        with self.assertRaisesRegex(ValueError, "source row 2"):
            ingestion.normalize("credit_notes", dict(upload, content=base64.b64encode(raw.encode()).decode()))

    def test_reject_malformed_workbook_and_formula_cells(self):
        from openpyxl import Workbook

        with self.assertRaisesRegex(ValueError, "Malformed XLSX"):
            ingestion.inspect(document("bad.xlsx", b"invalid"))
        book = Workbook()
        book.active.append(["id", "name"])
        book.active.append(["X", "=1+1"])
        out = io.BytesIO()
        book.save(out)
        with self.assertRaisesRegex(ValueError, "Formula"):
            ingestion.normalize("customers", document("formula.xlsx", out.getvalue(), worksheet="Sheet"))

    def test_session_expiry_and_revocation(self):
        from contextlib import closing

        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "session.sqlite3")
            token = store.create_session("reviewer", "account-revision")
            self.assertEqual(store.session(token)["actor"], "reviewer")
            with closing(store.connect()) as db, db:
                self.assertNotEqual(db.execute("SELECT token_hash FROM login_sessions").fetchone()[0], token)
                db.execute("UPDATE login_sessions SET expires='2000-01-01T00:00:00+00:00'")
            self.assertIsNone(store.session(token))
            token = store.create_session("reviewer", "account-revision")
            store.session(token, revoke=True)
            self.assertIsNone(store.session(token))
