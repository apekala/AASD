import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langgraph.store.memory import InMemoryStore

from src.history import get_training, load_history, save_accepted_plan, save_training
from src.nodes.training import SubmitDiagnosis, assess_training
from src.training_models import TrainingRecord


class TrainingAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryStore()
        self.config = {"configurable": {"user_id": "test"}}
        save_accepted_plan(self.store, "test", {
            "version": 1,
            "summary": "Weekly run-walk plan",
            "sessions": ["Wednesday: 20 min easy run-walk"],
            "rationale": "Build consistency",
            "sources": [],
            "is_draft": False,
        })
        save_training(self.store, "test", TrainingRecord(
            id="training",
            performed_at="2026-12-16T17:00:00+01:00",
            performed_at_estimated=False,
            received_at="2026-12-16T17:30:00+01:00",
            source="user_ui",
            activity="run-walk",
            summary="The user reported a 20-minute Wednesday run-walk.",
            metrics={},
            raw="I completed my 20-minute run-walk on Wednesday.",
        ))

    def assess(self, output):
        agent = Mock()
        agent.invoke.return_value = {
            "structured_response": output,
            "messages": [SimpleNamespace(type="tool")],
        }
        with patch("src.nodes.training.ChatGoogleGenerativeAI"), patch(
            "src.nodes.training.create_agent", return_value=agent
        ):
            return assess_training({"training_id": "training"}, self.config, self.store)

    def test_decision_based_on_missing_reports_does_not_trigger_replanning(self):
        result = self.assess(SubmitDiagnosis(
            severity="moderate",
            reason="Assumed that unlogged sessions were missed.",
            evidence="missing_history",
        ))

        self.assertEqual(result.goto, "__end__")
        self.assertFalse(load_history(self.store, "test")["feedback"])
        diagnosis = get_training(self.store, "test", "training").diagnosis
        self.assertEqual(diagnosis.severity, "none")
        self.assertIn("unknown status", diagnosis.reason)

    def test_reported_deviation_still_triggers_replanning(self):
        result = self.assess(SubmitDiagnosis(
            severity="moderate",
            reason="The user explicitly reported three missed sessions.",
            evidence="reported_events",
        ))

        self.assertEqual(result.goto, "create_plan")
        self.assertEqual(get_training(self.store, "test", "training").diagnosis.severity, "moderate")
        self.assertEqual(len(load_history(self.store, "test")["feedback"]), 1)
