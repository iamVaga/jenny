from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import Store
from research import Exhausted, Tools, investigate, gate, model_stage
from research_demo import seed, evaluate


class ResearchLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.store = Store(Path(cls.directory.name) / "research.sqlite3")
        cls.snapshots = seed(cls.store)

    def test_fixture_cases_and_provenance(self):
        result = evaluate(self.store, self.snapshots)
        self.assertEqual(len(result), 4)
        self.assertTrue(all(row["calls"] <= 12 for row in result))

    def test_snapshot_isolation(self):
        with self.assertRaises(LookupError):
            investigate(self.store, {"snapshot": self.snapshots["Postman"], "question": "Verify ARR"},
                        {"Synthetic Linear"})

    def test_rejects_unsupported_number_and_citation(self):
        check = {"code": "FIN-001", "title": "ARR", "status": "FAIL", "expected": "40", "observed": "50",
                 "evidence_refs": [{"source": "subscriptions", "line": 2}]}
        sources = {"subscriptions:2": {}, "claim:arr": {}}
        decision = gate(check, dict(check, observed="60"), sources, "USD")
        self.assertEqual(decision["status"], "REQUIRES_REVIEW")
        self.assertIsNone(decision["observed"])
        self.assertEqual(gate(check, check, {"claim:arr": {}}, "USD")["status"], "INSUFFICIENT_EVIDENCE")

    def test_provider_consent_and_output_allowlist(self):
        from time import monotonic
        scope = {"Synthetic Postman"}
        arguments = (self.store, "Synthetic Postman", scope, "openai", "prompt", "topics", {"arr"}, {},
                     monotonic() + 5)
        with patch("research.ai_adapter.provider") as provider:
            self.assertIsNone(model_stage(*arguments))
            provider.assert_not_called()
            self.store.ai_permission(self.snapshots["Postman"], "openai", "analyst", True, scope)
            try:
                provider.return_value.return_value = {"topics": ["unknown"]}
                self.assertIsNone(model_stage(*arguments))
                provider.return_value.return_value = {"topics": ["arr"]}
                self.assertEqual(model_stage(*arguments), ["arr"])
            finally:
                self.store.ai_permission(self.snapshots["Postman"], "openai", "analyst", False, scope)

    def test_unknown_question_does_not_claim_an_answer(self):
        result = investigate(self.store, {"snapshot": self.snapshots["Linear"], "question": "What is the founder's age?"},
                             {"Synthetic Linear"})
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["claims"], [])

    def test_tool_budget_is_enforced(self):
        tools = Tools(self.store, self.snapshots["Linear"], {"Synthetic Linear"}, 10)
        for _ in range(12):
            self.assertEqual(tools.call("metrics")["arr"], "330000.00")
        with self.assertRaises(Exhausted):
            tools.call("metrics")
        self.assertEqual(len(tools.events), 12)

    def test_deadline_returns_partial_answer(self):
        with patch("research.monotonic", side_effect=[0, 100, 100]):
            result = investigate(self.store, {"snapshot": self.snapshots["Linear"], "question": "Verify ARR"},
                                 {"Synthetic Linear"}, timeout=1)
        self.assertTrue(result["partial"])
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
