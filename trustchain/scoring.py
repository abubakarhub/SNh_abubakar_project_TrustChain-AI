"""The decision policy: four weighted factors -> p_approve -> approve / reject / refer.

score = sum(weight * signal) and p_approve = 1 / (1 + exp(-score)). Every
weight and threshold lives in config.py, and every factor lists the claims it
was computed from, so a verdict can be re-derived by hand from its trace.
"""
from __future__ import annotations

import math

from trustchain.config import (
    APPROVE_AT,
    CONFLICT_GAP_PCT,
    CONFLICT_PENALTY,
    CREDIT_MAX,
    CREDIT_MIN,
    CREDIT_NEUTRAL,
    CREDIT_SPAN,
    DTI_NEUTRAL,
    EMPLOYMENT_CAP_MONTHS,
    EMPLOYMENT_NEUTRAL_MONTHS,
    MIN_CONFIDENCE,
    POLICY_VERSION,
    REJECT_AT,
    REQUIRED_FIELDS,
    STALE_AFTER_DAYS,
    STALE_DISCOUNT,
    WEIGHTS,
)
from trustchain.conflicts import ResolvedField
from trustchain.schemas import DecisionLabel, FactorContribution, PolicyCheck, PolicyRecord


def _clip(x: float) -> float:
    return max(-1.0, min(1.0, x))


def logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _factor(name: str, value: float | None, signal: float, based_on: list[str], note: str = "") -> FactorContribution:
    weight = WEIGHTS[name]
    signal = round(_clip(signal), 4)
    return FactorContribution(
        name=name,
        value=None if value is None else round(value, 4),
        signal=signal,
        weight=weight,
        contribution=round(weight * signal, 4),
        based_on=based_on,
        note=note,
    )


def build_factors(resolved: dict[str, ResolvedField]) -> list[FactorContribution]:
    """Turn resolved field values into the four factor contributions.

    A factor whose inputs are missing contributes 0 and says so in its note.
    """
    factors: list[FactorContribution] = []

    # 1. Debt-to-income: lower is better; 0.40 is neutral.
    income, debt = resolved.get("monthly_income"), resolved.get("monthly_debt_payments")
    if income and debt and income.value > 0:
        dti = debt.value / income.value
        factors.append(_factor("debt_to_income", dti, (DTI_NEUTRAL - dti) / DTI_NEUTRAL, income.claim_ids + debt.claim_ids))
    else:
        lacking = [f for f, r in (("monthly_income", income), ("monthly_debt_payments", debt)) if not r]
        why = f"{', '.join(lacking)} missing" if lacking else "monthly_income is zero"
        factors.append(_factor("debt_to_income", None, 0.0, [], f"not computed: {why}"))

    # 2. Credit score, normalised to 0-1 for display; 680 is neutral.
    credit = resolved.get("credit_score")
    if credit:
        normalised = (credit.value - CREDIT_MIN) / (CREDIT_MAX - CREDIT_MIN)
        factors.append(_factor("credit_score", normalised, (credit.value - CREDIT_NEUTRAL) / CREDIT_SPAN, credit.claim_ids))
    else:
        factors.append(_factor("credit_score", None, 0.0, [], "not computed: credit_score missing"))

    # 3. Employment stability: months in the job, capped at 10 years; 3 years is neutral.
    employment = resolved.get("employment_months")
    if employment:
        months = min(employment.value, EMPLOYMENT_CAP_MONTHS)
        span = EMPLOYMENT_CAP_MONTHS - EMPLOYMENT_NEUTRAL_MONTHS
        factors.append(
            _factor("employment_stability", months / EMPLOYMENT_CAP_MONTHS, (months - EMPLOYMENT_NEUTRAL_MONTHS) / span, employment.claim_ids)
        )
    else:
        factors.append(_factor("employment_stability", None, 0.0, [], "not computed: employment_months missing"))

    # 4. Verification strength: share of required fields confirmed by 2+ agreeing sources.
    #    A bonus only: the signal is the share itself (0 to 1), earned by the confirming claims.
    confirmed = [f for f in REQUIRED_FIELDS if f in resolved and resolved[f].confirmed]
    share = len(confirmed) / len(REQUIRED_FIELDS)
    supporting = [cid for f in confirmed for cid in resolved[f].agreeing_claim_ids]
    note = f"confirmed by 2+ sources: {', '.join(confirmed) or 'nothing'}"
    factors.append(_factor("verification_strength", share, share, supporting, note))
    return factors


def score_factors(factors: list[FactorContribution]) -> tuple[float, float]:
    """Return (score, p_approve)."""
    score = round(sum(f.contribution for f in factors), 4)
    return score, round(logistic(score), 4)


def lean(p_approve: float) -> str:
    """The side the score leans to, even when the case is referred."""
    return "approve" if p_approve >= 0.5 else "reject"


def decide(p_approve: float, confidence: float) -> DecisionLabel:
    """Decide automatically only when both the score and the confidence are clear."""
    if p_approve >= APPROVE_AT and confidence >= MIN_CONFIDENCE:
        return "approve"
    if p_approve <= REJECT_AT and confidence >= MIN_CONFIDENCE:
        return "reject"
    return "refer"


def policy_record(p_approve: float, confidence: float) -> PolicyRecord:
    """Write down the policy constraints behind a decision: each cut-off, and whether it held."""
    checks = [
        PolicyCheck(
            constraint="approval score high enough to approve",
            rule=f"p_approve >= {APPROVE_AT:.2f}",
            actual=p_approve,
            passed=p_approve >= APPROVE_AT,
        ),
        PolicyCheck(
            constraint="approval score low enough to reject",
            rule=f"p_approve <= {REJECT_AT:.2f}",
            actual=p_approve,
            passed=p_approve <= REJECT_AT,
        ),
        PolicyCheck(
            constraint="confidence high enough to decide without a human",
            rule=f"calibrated_confidence >= {MIN_CONFIDENCE:.2f}",
            actual=confidence,
            passed=confidence >= MIN_CONFIDENCE,
        ),
    ]
    decision = decide(p_approve, confidence)
    if decision == "refer":
        reasons = []
        if not (checks[0].passed or checks[1].passed):
            reasons.append("the approval score is between the reject and approve cut-offs")
        if not checks[2].passed:
            reasons.append("confidence is below the minimum for an automatic verdict")
        applied = "refer: " + " and ".join(reasons)
    else:
        applied = f"{decision}: the approval score cleared the {decision} cut-off and confidence cleared the minimum"
    return PolicyRecord(
        version=POLICY_VERSION,
        thresholds={
            "approve_at": APPROVE_AT,
            "reject_at": REJECT_AT,
            "min_confidence": MIN_CONFIDENCE,
            "conflict_gap_pct": CONFLICT_GAP_PCT,
            "confidence_penalty_per_conflict": CONFLICT_PENALTY,
            "stale_after_days": STALE_AFTER_DAYS,
            "stale_discount": STALE_DISCOUNT,
        },
        weights=dict(WEIGHTS),
        checks=checks,
        applied=applied,
    )
