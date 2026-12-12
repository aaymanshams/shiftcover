"""Plain data types for the matching engine. No database or LLM code in this package."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

# Weekday (0 = Monday) -> list of (start_minute, end_minute) in agency local time.
# end_minute may be 1440 (midnight). Overnight availability is two windows on two days.
Availability = Mapping[int, Sequence[tuple[int, int]]]


@dataclass(frozen=True)
class AssignedShift:
    shift_id: int
    client_id: int
    start: datetime  # aware, UTC
    end: datetime


@dataclass(frozen=True)
class CaregiverProfile:
    id: int
    name: str
    gender: str
    languages: frozenset[str]
    skills: frozenset[str]
    home_lat: float
    home_lon: float
    availability: Availability
    cpr_expires: date
    tb_expires: date
    pet_allergy: bool
    acceptance_rate: float
    hire_date: date
    assigned_shifts: Sequence[AssignedShift] = ()
    past_visits_by_client: Mapping[int, int] = field(default_factory=dict)
    # Local dates on which this caregiver called out of a shift.
    called_out_days: frozenset[date] = frozenset()


@dataclass(frozen=True)
class ClientProfile:
    id: int
    lat: float
    lon: float
    gender_preference: str | None = None
    language_required: str | None = None
    has_pets: bool = False
    is_vip: bool = False
    preferred_caregiver_ids: frozenset[int] = frozenset()
    do_not_send_ids: frozenset[int] = frozenset()


@dataclass(frozen=True)
class ShiftRequest:
    shift_id: int
    client: ClientProfile
    start: datetime  # aware, UTC
    end: datetime
    required_skills: frozenset[str] = frozenset()
    original_caregiver_id: int | None = None


@dataclass(frozen=True)
class ScoringWeights:
    distance: float = 0.30
    preferred: float = 0.20
    continuity: float = 0.20
    reliability: float = 0.15
    hours_balance: float = 0.15


@dataclass(frozen=True)
class AgencyPolicy:
    timezone: str = "America/Chicago"
    allow_overtime: bool = False
    max_weekly_hours: float = 40.0
    max_distance_km: float = 40.0  # distance score reaches 0 here
    weights: ScoringWeights = ScoringWeights()


@dataclass(frozen=True)
class ConstraintFailure:
    code: str
    detail: str


@dataclass(frozen=True)
class CandidateResult:
    caregiver_id: int
    eligible: bool
    failures: tuple[ConstraintFailure, ...]
    score: float
    breakdown: dict
    rank: int | None = None
