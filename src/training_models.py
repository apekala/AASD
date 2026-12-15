"""Models of a registered training, as stored in the history store.

Pydantic validates them when they are read back, and parses ISO 8601 strings into
timezone-aware datetimes, so trainings sort chronologically whatever offset they carry.
"""

from pydantic import AwareDatetime, BaseModel, Field

from src.state import Severity


class Metric(BaseModel):
    value: str | int | float = Field(
        description="A number, or a string when the value is not a single number, e.g. '5x5 @ 80'."
    )
    unit: str = Field(default="", description="Unit of the value, empty when there is none.")


class TrainingDiagnosis(BaseModel):
    severity: Severity
    reason: str
    plan_version: int  # the accepted plan the training was compared against


class TrainingRecord(BaseModel):
    id: str
    performed_at: AwareDatetime
    performed_at_estimated: bool  # True when the input had no usable date
    received_at: AwareDatetime
    source: str  # free label, e.g. "user_ui" or "strava_webhook"
    activity: str  # short label, e.g. "running", "strength", "rest day"
    summary: str
    metrics: dict[str, Metric]  # names chosen by the LLM
    raw: str  # the original input
    diagnosis: TrainingDiagnosis | None = None
