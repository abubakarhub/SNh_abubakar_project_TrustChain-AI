"""Outcome feedback loop: learn how far to trust each source type.

Each source type has a Beta(alpha, beta) reliability, starting at Beta(8, 2).
When the real outcome of a case is recorded, two rules update it:

1. Agreement (every recorded case, referred ones included). On a field that
   three or more documents state, if the other documents agree with each other,
   a claim that agrees with them adds 1 to its source type's alpha and a claim
   that contradicts them adds 1 to its beta. This judges who told the truth
   without any ground truth, so an inflating document is caught even when the
   loan happens to be repaid.
2. Outcome (approve or reject decisions only; off by default, see
   config.OUTCOME_UPDATES). Every claim that fed the score is checked: did it
   push towards the verdict that turned out right? Yes -> alpha + 1, no ->
   beta + 1. It is off because most loans are repaid and an inflated income
   pushes towards approve, so this rule rewards the inflating source.

The outcome itself still teaches the system: it refits the confidence
calibration (pipeline.recalibrate) and drives error attribution.

Every update is written to the trace (outcome.reliability_updates), so the
learning step is audited like the decision itself.
"""
from __future__ import annotations

from statistics import median

from trustchain import config
from trustchain.config import AGREEMENT_MIN_SOURCES, CONFLICT_GAP_PCT
from trustchain.conflicts import gap_pct, usable
from trustchain.schemas import DecisionTrace, Outcome, ReliabilityUpdate
from trustchain.scoring import lean
from trustchain.store import Store, now_iso


def claim_pushes(trace: DecisionTrace) -> dict[str, float]:
    """How far each claim moved the score (positive = towards approve).

    A factor's contribution is split equally across the claims it was based
    on; a claim used by several factors gets the sum. Error attribution uses
    the same numbers, so feedback and attribution always agree.
    """
    pushes: dict[str, float] = {}
    for factor in trace.factors:
        if not factor.based_on:
            continue
        share = factor.contribution / len(factor.based_on)
        for claim_id in factor.based_on:
            pushes[claim_id] = pushes.get(claim_id, 0.0) + share
    return {claim_id: round(push, 4) for claim_id, push in pushes.items()}


def agreement_votes(trace: DecisionTrace) -> list[ReliabilityUpdate]:
    """Rule 1: judge each claim against the other documents that state the same field.

    A claim is judged only when at least AGREEMENT_MIN_SOURCES documents state
    the field and all the *other* claims agree with each other (within the
    conflict gap). With two claims, or when the others disagree among
    themselves, there is no consensus and nothing is judged. Stale documents
    are not judged: an old bank statement is expected to show older numbers,
    and the conflict check already halves its weight.
    """
    source_type = {s.source_id: s.type for s in trace.sources}
    stale = {s.source_id for s in trace.sources if s.stale}
    by_field: dict[str, list] = {}
    for claim in trace.claims:
        if usable(claim):
            by_field.setdefault(claim.field, []).append(claim)

    votes: list[ReliabilityUpdate] = []
    for field, group in by_field.items():
        if len({c.source_id for c in group}) < AGREEMENT_MIN_SOURCES:
            continue
        for claim in group:
            if claim.source_id in stale:
                continue
            others = [float(o.value) for o in group if o is not claim]
            if gap_pct(min(others), max(others)) > CONFLICT_GAP_PCT:
                continue  # the other documents disagree among themselves: no consensus
            consensus = median(others)
            gap = gap_pct(float(claim.value), consensus)
            agrees = gap <= CONFLICT_GAP_PCT
            votes.append(
                ReliabilityUpdate(
                    rule="agreement",
                    claim_id=claim.claim_id,
                    source_type=source_type[claim.source_id],
                    helped=agrees,
                    reason=(
                        f"{field} {float(claim.value):,.0f} is {gap:.0f}% from the {len(others)} other documents "
                        f"({consensus:,.0f}), which agree with each other: "
                        + ("agrees" if agrees else "contradicts them")
                    ),
                )
            )
    return votes


def outcome_votes(trace: DecisionTrace, actual: str) -> list[ReliabilityUpdate]:
    """Rule 2: for an approve or reject decision, did each claim push towards the right verdict?"""
    if trace.decision == "refer":
        return []
    source_type = {s.source_id: s.type for s in trace.sources}
    claims = {c.claim_id: c for c in trace.claims}
    right = correct_decision(actual)
    right_direction = 1 if right == "approve" else -1
    votes: list[ReliabilityUpdate] = []
    for claim_id, push in claim_pushes(trace).items():
        if push == 0:
            continue  # the claim did not move the score either way
        helped = push * right_direction > 0
        votes.append(
            ReliabilityUpdate(
                rule="outcome",
                claim_id=claim_id,
                source_type=source_type[claims[claim_id].source_id],
                helped=helped,
                reason=f"pushed the score {push:+.2f}, {'towards' if helped else 'away from'} the right verdict ({right})",
            )
        )
    return votes


def correct_decision(actual: str) -> str:
    """With hindsight: a loan that was repaid should have been approved."""
    return "approve" if actual == "repaid" else "reject"


def lean_was_correct(trace: DecisionTrace, actual: str) -> bool:
    """Was the side the score leaned to right? Defined for referred cases too."""
    return lean(trace.p_approve) == correct_decision(actual)


def make_outcome(trace: DecisionTrace, actual: str) -> Outcome:
    correct = correct_decision(actual)
    was_correct = None if trace.decision == "refer" else trace.decision == correct
    return Outcome(actual=actual, correct_decision=correct, was_correct=was_correct, recorded_at=now_iso())


def apply_outcome(trace: DecisionTrace, actual: str, store: Store) -> DecisionTrace:
    """Attach the outcome to the trace and update source reliabilities, recording every update."""
    trace.outcome = make_outcome(trace, actual)
    updates = agreement_votes(trace)
    if config.OUTCOME_UPDATES:
        updates += outcome_votes(trace, actual)
    for update in updates:
        store.update_reliability(update.source_type, update.helped)
    trace.outcome.reliability_updates = updates
    store.log_reliability(trace.case_id)
    return trace
