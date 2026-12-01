import json
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import Handler, ROOT, Store, ThreadingHTTPServer
from engine import parse, verify


class Workflow(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "test.sqlite3"
        self.store = Store(self.path)

    def sample(self, revision=False):
        name = "demo-b.csv" if revision else "demo-a.csv"
        return dict(workspace="Synthetic", name=name, csv=(ROOT / name).read_text(),
                    as_of="2026-11-30" if revision else "2026-10-31", reported="54000", concentration="60")

    def test_lifecycle(self):
        baseline = self.store.add(self.sample())
        self.assertEqual(self.store.add(self.sample()), baseline)
        revised = self.store.add(self.sample(True))
        report = Store(self.path).get(revised)["report"]
        self.assertEqual(report["arr"], "36000.00")
        self.assertEqual(report["mrr"], "3000.00")
        self.assertEqual(report["revision"]["changed"], ["S02"])
        self.assertEqual(report["revision"]["added"], ["S04"])
        self.assertEqual(report["revision"]["previous_arr"], "54000.00")
        self.assertEqual(report["revision"]["new_failures"], ["FIN-001", "FIN-003", "FIN-004", "FIN-013"])
        self.assertEqual(report["tests"][1]["evidence"], [5])
        self.store.review(dict(snapshot=revised, code="FIN-003", decision="confirmed", note="One-time fee"))
        self.assertEqual(self.store.get(revised)["reviews"][0]["decision"], "confirmed")
        self.assertEqual(self.store.get(baseline)["report"]["arr"], "54000.00")

    def test_invalid_import_is_atomic(self):
        payload = self.sample()
        payload["csv"] = payload["csv"].replace("18000,USD", "18000,EUR")
        with self.assertRaises(ValueError):
            self.store.add(payload)
        self.assertEqual(self.store.history(), [])

    def test_duplicate_withholds_reconstruction(self):
        raw = self.sample()["csv"]
        rows = parse((raw + raw.splitlines()[-1] + "\n").encode())
        report = verify(rows, "2026-10-31", Decimal("54000"))
        self.assertIsNone(report["arr"])
        self.assertEqual(report["tests"][0]["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(report["tests"][3]["evidence"], [4, 5])

    def test_http_workflow(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.store = self.store
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        root = f"http://127.0.0.1:{server.server_port}"

        def request(path, payload=None, headers=None):
            headers = headers or {}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode() if payload is not None else None
            with urlopen(Request(root + path, body, headers), timeout=5) as response:
                return response.read()

        self.assertIn(b"Revenue verification", request("/"))
        baseline = json.loads(request("/api/v1/snapshots", self.sample()))["id"]
        revised = json.loads(request("/api/v1/snapshots", self.sample(True)))["id"]
        self.assertNotEqual(baseline, revised)
        self.assertIn(b"FIN-003", request(f"/api/v1/snapshots/{revised}/findings.csv"))
        model = json.loads(request("/api/v1/scenarios",
                                   dict(snapshot=revised, churn=10, multiple=5, threshold=160000)))
        self.assertEqual(model["stressed"], "162000.00")
        self.assertEqual(model["break_even_churn"], "11.11")
        with self.assertRaises(HTTPError) as error:
            request("/api/v1/snapshots", headers={"Host": "untrusted.example"})
        self.assertEqual(error.exception.code, 403)
