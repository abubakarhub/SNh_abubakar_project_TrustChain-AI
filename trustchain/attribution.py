"""Error attribution: when a decision was wrong, say what misled it.

Claims are ranked by how far they pushed the score towards the wrong verdict.
The main cause is then named by five rules, checked in a fixed order.
"""
from __future__ import annotations

from statistics import median

from trustchain.config import (
    APPROVE_AT,
    CONFLICT_GAP_PCT,
    FACTOR_FIELDS,
    REJECT_AT,
    THRESHOLD_BAND,
    TOP_FACTORS,
    UNRELIABLE_BELOW,
)
from trustchain.conflicts import gap_pct, usable
from trustchain.feedback import claim_pushes
from trustchain.schemas import Attribution, DecisionTrace, MisleadingClaim


def rank_misleading_claims(trace: DecisionTrace) -> list[MisleadingClaim]:
    """Claims that pushed towards the wrong verdict, strongest first."""
    wrong_direction = 1 if trace.decision == "approve" else -1
    claims = {c.claim_id: c for c in trace.claims}
    source_type = {s.source_id: s.type for s in trace.sources}
    ranked = [
        MisleadingClaim(
            claim_id=claim_id,
            field=claims[claim_id].field,
            source_id=claims[claim_id].source_id,
            source_type=source_type[claims[claim_id].source_id],
            push=round(push * wrong_direction, 4),
        )
        for claim_id, push in claim_pushes(trace).items()
        if push * wrong_direction > 0
    ]
    return sorted(ranked, key=lambda m: (-m.push, int(m.claim_id[1:])))


def trusted_the_outlier(trace: DecisionTrace, field: str) -> bool:
    """True if a conflict on this field trusted the claim the other sources disagreed with.

    Needs at least two other sources that agree with each other; with only two
    claims in total there is no consensus to compare against.
    """
    conflict = next((c for c in trace.conflicts if c.field == field), None)
    if conflict is None:
        return False
    values = {c.claim_id: float(c.value) for c in trace.claims if c.claim_id in conflict.claim_ids and usable(c)}
    trusted = values.pop(conflict.trusted_claim_id, None)
    if trusted is None or len(values) < 2:
        return False
    others_agree = gap_pct(min(values.values()), max(values.values())) <= CONFLICT_GAP_PCT
    consensus = median(values.values())
    return others_agree and gap_pct(trusted, consensus) > CONFLICT_GAP_PCT


def attribute(trace: DecisionTrace, reliability: dict[str, float]) -> Attribution | None:
    """Name the main cause of a wrong decision. Returns None if it was not wrong."""
    if trace.outcome is None or trace.outcome.was_correct is not False:
        return None
    ranked = rank_misleading_claims(trace)
    top = ranked[0] if ranked else None
    missing_top = [
        field for factor in TOP_FACTORS for field in FACTOR_FIELDS[factor] if field in trace.missing
    ]
    near_cutoff = min(abs(trace.p_approve - APPROVE_AT), abs(trace.p_approve - REJECT_AT)) <= THRESHOLD_BAND

    if top and reliability[top.source_type] < UNRELIABLE_BELOW:
        cause = "unreliable_source"
        detail = (
            f"The most misleading claim, {top.claim_id} ({top.field}), came from {top.source_type}, "
            f"whose reliability is now {reliability[top.source_type]:.2f}, below {UNRELIABLE_BELOW:.2f}."
        )
    elif top and trusted_the_outlier(trace, top.field):
        cause = "conflict_resolved_wrongly"
        detail = (
            f"Sources conflicted on {top.field}. The policy trusted {top.claim_id} ({top.source_type}), "
            "but the other sources agreed with each other and not with it."
        )
    elif missing_top:
        cause = "missing_information"
        detail = f"{', '.join(missing_top)} was missing, so one of the two heaviest factors could not be computed."
    elif near_cutoff:
        cause = "policy_threshold"
        detail = (
            f"p_approve was {trace.p_approve:.2f}, within {THRESHOLD_BAND:.2f} of a cut-off "
            f"({APPROVE_AT:.2f} approve, {REJECT_AT:.2f} reject)."
        )
    else:
        cause = "policy_weights"
        detail = (
            "None of the more specific causes applied: the most misleading claim's source is not below the "
            "reliability threshold, no conflict on its field trusted an outlier, no input of a top factor was "
            "missing, and the score was not near a cut-off. That leaves the factor weights, or plain chance in "
            "the outcome."
        )
    return Attribution(cause=cause, detail=detail, misleading_claims=ranked)
