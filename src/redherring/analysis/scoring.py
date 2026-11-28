"""Risk and credibility scores. Simple, transparent formulas; documented in the output."""

from __future__ import annotations

from redherring.models import PromiseStatus, RedFlag, Severity

SEVERITY_POINTS = {Severity.HIGH: 25, Severity.MEDIUM: 12, Severity.LOW: 5}

RISK_FORMULA = "Sum of flag points (high 25, medium 12, low 5), capped at 100."
CREDIBILITY_FORMULA = (
    "100 x kept / (kept + missed + dropped), over promises whose "
    "outcome is known; None if fewer than 5 resolved promises (too few to score)."
)


def prospectus_risk_score(flags: list[RedFlag]) -> float:
    return float(min(100, sum(SEVERITY_POINTS[f.severity] for f in flags)))


def credibility_score(counts: dict[PromiseStatus, int], min_resolved: int = 5) -> float | None:
    kept = counts.get(PromiseStatus.KEPT, 0)
    resolved = kept + counts.get(PromiseStatus.MISSED, 0) + counts.get(PromiseStatus.DROPPED, 0)
    if resolved < min_resolved:
        return None
    return round(100 * kept / resolved, 1)
