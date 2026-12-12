from collections.abc import Iterable

from .constraints import check_all
from .scoring import score
from .types import AgencyPolicy, CandidateResult, CaregiverProfile, ShiftRequest


def evaluate(cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy) -> CandidateResult:
    failures = check_all(cg, shift, policy)
    total, breakdown = score(cg, shift, policy)
    return CandidateResult(
        caregiver_id=cg.id,
        eligible=not failures,
        failures=failures,
        score=total if not failures else 0.0,
        breakdown=breakdown,
    )


def rank_candidates(
    caregivers: Iterable[CaregiverProfile],
    shift: ShiftRequest,
    policy: AgencyPolicy,
    order: str = "score",
) -> list[CandidateResult]:
    """Evaluate everyone. Eligible candidates come first, ranked 1..n; ineligible have rank None.

    order="score" ranks by soft score. order="seniority" ranks by hire date (oldest first) and is
    used only for the baseline in the evals.
    """
    cg_list = list(caregivers)
    results = [evaluate(cg, shift, policy) for cg in cg_list]
    hire = {cg.id: cg.hire_date for cg in cg_list}

    eligible = [r for r in results if r.eligible]
    if order == "seniority":
        eligible.sort(key=lambda r: (hire[r.caregiver_id], r.caregiver_id))
    else:
        eligible.sort(key=lambda r: (-r.score, r.caregiver_id))

    ranked = [
        CandidateResult(r.caregiver_id, True, (), r.score, r.breakdown, rank=i + 1)
        for i, r in enumerate(eligible)
    ]
    ineligible = sorted((r for r in results if not r.eligible), key=lambda r: r.caregiver_id)
    return ranked + ineligible
