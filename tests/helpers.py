"""Small builders so tests can state a scenario in a few lines."""
from __future__ import annotations

from trustchain.schemas import Claim, DecisionTrace, FactorContribution, Source, SourceRef

PRIOR = {"application_form": 0.8, "credit_report": 0.8, "bank_statement": 0.8, "employer_letter": 0.8}
TYPE_OF = {"s1": "application_form", "s2": "credit_report", "s3": "bank_statement", "s4": "employer_letter"}


def source(source_id: str, timestamp: str = "2026-10-01", text: str = "") -> Source:
    return Source(source_id=source_id, case_id="case_test", type=TYPE_OF[source_id], timestamp=timestamp, text=text)


def claim(claim_id: str, field: str, value: float, source_id: str, verified: bool = True) -> Claim:
    return Claim(claim_id=claim_id, field=field, value=value, source_id=source_id, quote="q", quote_verified=verified)


def factor(name: str, contribution: float, based_on: list[str]) -> FactorContribution:
    return FactorContribution(name=name, value=0.0, signal=0.0, weight=1.0, contribution=contribution, based_on=based_on)


def trace(
    decision: str,
    claims: list[Claim],
    factors: list[FactorContribution],
    p_approve: float = 0.9,
    conflicts: list | None = None,
    missing: list[str] | None = None,
) -> DecisionTrace:
    used = sorted({c.source_id for c in claims})
    return DecisionTrace(
        trace_id="tr_test",
        case_id="case_test",
        created_at="2026-12-05T21:00:00+05:30",
        policy_version="v1",
        extractor="regex",
        sources=[SourceRef(source_id=s, type=TYPE_OF[s], timestamp="2026-10-01", reliability=0.8) for s in used],
        claims=claims,
        conflicts=conflicts or [],
        missing=missing or [],
        factors=factors,
        score=round(sum(f.contribution for f in factors), 4),
        p_approve=p_approve,
        raw_confidence=0.7,
        calibrated_confidence=0.7,
        calibration="identity",
        decision=decision,
    )
