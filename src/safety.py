"""Immediate response for the chest pain and breathing difficulty in M03."""

import re
import unicodedata

from src.state import AppState, planning_round_reset

# https://pacjent.gov.pl/kiedy-wezwac-karetke
EMERGENCY_NOTICE = (
    "Przerwij wysiłek. Natychmiast zadzwoń pod numer 112 lub 999 w Polsce. "
    "Jeśli jesteś w innym kraju, zadzwoń pod lokalny numer alarmowy."
)
_CHEST = re.compile(
    r"\b(?:(?:bol\w*|ucisk\w*|kluj\w*)\s+(?:(?:w|za)\s+)?(?:klat\w*|mostk\w*)"
    r"|chest\s+(?:pain|pressure|tightness))\b"
)
_BREATHING = re.compile(
    r"\b(?:dusznosc\w*|brak\s+tchu|nie\s+mog[eę]\s+oddychac|"
    r"shortness\s+of\s+breath|(?:difficulty|trouble)\s+breathing|"
    r"(?:cannot|can't)\s+breathe)\b"
)
_NEGATION = re.compile(
    r"\b(?:bez|brak|nie\s+(?:mam|czuje|odczuwam|bylo)|no|without|denies)\s+"
    r"(?:(?:siln\w*|duz\w*|severe)\s+)?$"
)


def reports_emergency(text: str) -> bool:
    """Recognize the two reported symptoms in Polish or English."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    for pattern in (_CHEST, _BREATHING):
        if not any(
            not _NEGATION.search(normalized[:match.start()])
            for match in pattern.finditer(normalized)
        ):
            return False
    return True


def stop_for_emergency(_state: AppState | None = None) -> AppState:
    """End the run before recording a training or producing a plan."""
    return {
        **planning_round_reset(),
        "emergency_notice": EMERGENCY_NOTICE,
        "user_update": None,
        "training_input": None,
        "training_id": None,
        "pending_interaction": None,
        "plan": None,
        "log": [EMERGENCY_NOTICE],
    }
