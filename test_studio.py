import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import Store, now
import studio


class Studio(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "studio.sqlite3")
        self.payload = dict(workspace="Alpha", name="subs.csv", as_of="2026-10-31",
                            csv="id,customer,amount,currency,interval,start,end,kind,reported_active\n"
                                "S,C,100,USD,monthly,2026-10-01,,recurring,yes\n")
        self.snapshot = self.store.add(self.payload)
        self.rule = studio.compile_text("Flag customer concentration above 15 percent")

    def call(self, action, actor="analyst", role="analyst", allowed=None, **fields):
        return studio.action(self.store, dict(snapshot=self.snapshot, action=action, **fields),
                             actor, role, {"Alpha"} if allowed is None else allowed, now())

    def test_versioned_continuous_execution_and_isolation(self):
        first = self.call("create", library="Revenue", definition=self.rule)
        with self.assertRaises(PermissionError):
            self.call("approve", **first)
        with self.assertRaises(LookupError):
            self.call("approve", actor="reviewer", role="reviewer", allowed={"Beta"}, **first)
        with self.assertRaises(LookupError):
            studio.action(self.store, dict(snapshot=self.store.add(dict(self.payload, workspace="Beta")),
                                           action="enable", **first), "other", "owner", {"Beta"}, now())
        self.call("approve", actor="reviewer", role="reviewer", **first)
        self.call("enable", **first)
        published = self.store.add(self.payload)
        result = self.store.get(published)["report"]["tests"][-1]
        self.assertEqual((result["status"], result["version"]), ("FAIL", 1))
        self.assertEqual(self.store.evidence_at(published, "finding:" + result["finding_id"], 0)["node"]["kind"],
                         "finding")
        second = self.call("revise", rule=first["rule"], definition=dict(self.rule, threshold="100"))
        self.call("approve", actor="reviewer", role="reviewer", **second)
        self.call("enable", **second)
        revised_id = self.store.add(self.payload)
        revised = self.store.get(revised_id)["report"]
        self.assertEqual(revised["tests"][-1]["status"], "PASS")
        self.assertEqual(self.store.get(published)["report"]["tests"][-1]["status"], "FAIL")
        self.assertTrue(any(item["event"] == "resolved" for item in revised["alerts"]))
        self.store.schedule(revised_id, 5)
        self.store.run_due()
        self.assertEqual(self.store.get(revised_id)["studio_runs"][0]["outcomes"][0]["version"], 2)
        self.call("enable", **first)
        restored = self.store.add(self.payload)
        self.assertEqual(self.store.get(restored)["report"]["tests"][-1]["version"], 1)
        self.assertEqual(len(studio.audit(self.store, "Alpha")), 7)
        self.assertEqual(studio.audit(self.store, "Beta"), [])

    def test_evaluation_boundaries(self):
        data = self.store.get(self.snapshot)
        report, options = data["report"], data["options"]
        cases = (
            (dict(self.rule, threshold="100"), report, None, "PASS"),
            (dict(self.rule, threshold="99", materiality="1"), report, None, "PASS"),
            (dict(self.rule, threshold="99"), report, None, "FAIL"),
            (dict(self.rule, operator="eq", threshold="100"), report, None, "FAIL"),
            (dict(self.rule, operator="between", threshold="80", upper="100"), report, None, "FAIL"),
            (dict(self.rule, max_age_days=2), report, date(2026, 11, 4), "INSUFFICIENT_EVIDENCE"),
            (self.rule, dict(report, concentration=None), None, "INSUFFICIENT_EVIDENCE"),
            (dict(self.rule, operator="pct_change"), report, None, "INSUFFICIENT_EVIDENCE"),
            (dict(self.rule, currency="EUR"), report, None, "NOT_APPLICABLE"),
            (dict(self.rule, period="monthly"), report, None, "INSUFFICIENT_EVIDENCE"),
        )
        for rule, values, clock, expected in cases:
            with self.subTest(rule=rule, expected=expected):
                self.assertEqual(studio.evaluate(studio.validate(rule), values, options, clock=clock)["status"], expected)
        for rule in (dict(self.rule, unit="currency"), dict(self.rule, metric="run_python"),
                     dict(self.rule, operator="eq", threshold="0", exclusion="zero_value")):
            with self.assertRaises(ValueError):
                studio.validate(rule)
        with self.assertRaises(ValueError):
            studio.compile_text("Execute a formula from uploaded cells")
