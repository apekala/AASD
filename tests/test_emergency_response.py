import unittest
from unittest.mock import patch

from langgraph.types import Command

from src.graph import build_graph
from src.history import load_history, recent_trainings
from src.main import ask_interaction
from src.runs import first_run_input, follow_up_input, register_training_input
from src.safety import EMERGENCY_NOTICE, reports_emergency


REPORT = (
    "Podczas biegu nagle pojawił się silny ból w klatce i duża duszność. "
    "Nadal to trwa. Mam biec dalej? Jestem w Polsce."
)


class EmergencyResponseTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_graph()
        self.config = {"configurable": {"thread_id": "test", "user_id": "test"}}
        for target in (
            "src.nodes.training._register_llm",
            "src.nodes.training.create_agent",
            "src.nodes.planner._planner_llm",
            "src.nodes.interviewer._followup_llm",
        ):
            self.enterContext(
                patch(target, side_effect=AssertionError("Emergency reached a model-backed node"))
            )

    def assert_emergency_stop(self, result):
        self.assertEqual(result["log"][-1], EMERGENCY_NOTICE)
        self.assertIn("112 lub 999", result["emergency_notice"])
        self.assertIsNone(result.get("plan"))
        self.assertFalse(self.graph.get_state(self.config).next)
        store = self.graph.store
        self.assertFalse(recent_trainings(store, "test", 10))
        self.assertFalse(load_history(store, "test")["feedback"])

    def test_training_report_stops_before_registration(self):
        self.assert_emergency_stop(self.graph.invoke(register_training_input(REPORT), self.config))

    def test_change_report_stops_before_planning(self):
        report = (
            "Biegnę teraz i nagle poczułem silny ból w klatce piersiowej oraz mam dużą duszność. "
            "Objawy nadal trwają. Mam kontynuować? Jestem w Polsce."
        )
        self.assert_emergency_stop(self.graph.invoke(follow_up_input(report), self.config))

    def test_first_run_goal_stops_before_planning(self):
        self.graph.invoke(first_run_input(), self.config)
        answers = {"sport": "bieganie", "level": "Beginner", "days_per_week": "3", "goal": REPORT}
        self.assert_emergency_stop(self.graph.invoke(Command(resume=answers), self.config))
        self.assertFalse(load_history(self.graph.store, "test")["user_facts"])

    def test_cli_stops_collecting_ordinary_answers(self):
        initial = self.graph.invoke(first_run_input(), self.config)["__interrupt__"][0].value
        with patch("src.main.ask_question", return_value=REPORT) as ask:
            answers = ask_interaction(initial)
        ask.assert_called_once()
        self.assert_emergency_stop(self.graph.invoke(Command(resume=answers), self.config))

    def test_does_not_match_an_unrelated_injury_or_a_denied_symptom(self):
        for report in (
            "Boli mnie kolano i chcę zmienić trening.",
            "Mam ból w klatce piersiowej bez duszności.",
            "Mam ból w klatce piersiowej, ale nie mam duszności.",
            "I have shortness of breath but no chest pain.",
        ):
            with self.subTest(report=report):
                self.assertFalse(reports_emergency(report))
