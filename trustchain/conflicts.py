"""Cross-source conflicts, the missing-information check, and field resolution.

Plain Python, no LLM. Given the same claims and the same source reliabilities
this always produces the same conflicts and the same field values.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from trustchain.config import (
    CONFLICT_GAP_PCT,
    REQUIRED_FIELDS,
    SOURCE_TYPES,
    STALE_AFTER_DAYS,
    STALE_DISCOUNT,
)
from trustchain.schemas import Claim, Conflict, Source


@dataclass
class ResolvedField:
    """The value the policy will use for a field, and where it came from."""

    value: float
    claim_ids: list[str]  # claims the value was built from
    agreeing_claim_ids: list[str]  # claims within the allowed gap of the value
    confirmed: bool  # True when 2+ sources agree on the value


def usable(claim: Claim) -> bool:
    """A claim counts only if its quote was found and its value is a number."""
    return claim.quote_verified and isinstance(claim.value, (int, float))


def gap_pct(a: float, b: float) -> float:
    """|a - b| / max(a, b) * 100. Two zeros have no gap."""
    largest = max(abs(a), abs(b))
    return 0.0 if largest == 0 else abs(a - b) / largest * 100


# --- sources ---------------------------------------------------------------
def stale_source_ids(sources: list[Source]) -> set[str]:
    """Sources much older than the newest document in the same file."""
    if not sources:
        return set()
    newest = max(date.fromisoformat(s.timestamp) for s in sources)
    return {
        s.source_id
        for s in sources
        if (newest - date.fromisoformat(s.timestamp)).days > STALE_AFTER_DAYS
    }


def source_weights(sources: list[Source], reliability: dict[str, float]) -> dict[str, float]:
    """Weight per source_id: its type's current reliability, halved if stale."""
    stale = stale_source_ids(sources)
    return {
        s.source_id: reliability[s.type] * (STALE_DISCOUNT if s.source_id in stale else 1.0)
        for s in sources
    }


def missing_documents(sources: list[Source]) -> list[str]:
    present = {s.type for s in sources}
    return [t for t in SOURCE_TYPES if t not in present]


# --- conflicts -------------------------------------------------------------
def _by_field(claims: list[Claim]) -> dict[str, list[Claim]]:
    grouped: dict[str, list[Claim]] = {}
    for claim in claims:
        if usable(claim):
            grouped.setdefault(claim.field, []).append(claim)
    return grouped


def find_conflicts(claims: list[Claim], sources: list[Source], reliability: dict[str, float]) -> list[Conflict]:
    """A field conflicts when its lowest and highest claims differ by > 15%.

    The claim from the most reliable source is trusted. If reliabilities tie
    (they all do before any feedback), the newest document wins.
    """
    weights = source_weights(sources, reliability)
    by_id = {s.source_id: s for s in sources}
    stale = stale_source_ids(sources)
    conflicts: list[Conflict] = []
    for field, group in _by_field(claims).items():
        if len(group) < 2:
            continue
        values = [float(c.value) for c in group]
        gap = gap_pct(min(values), max(values))
        if gap <= CONFLICT_GAP_PCT:
            continue

        def rank(claim: Claim) -> tuple[float, str, str]:
            return (round(weights[claim.source_id], 6), by_id[claim.source_id].timestamp, claim.source_id)

        trusted = max(group, key=rank)
        top = rank(trusted)[0]
        tied = [c for c in group if c is not trusted and rank(c)[0] == top]

        def label(claim: Claim) -> str:
            note = ", stale so halved" if claim.source_id in stale else ""
            return f"{claim.claim_id} {by_id[claim.source_id].type} {weights[claim.source_id]:.2f}{note}"

        others = "; ".join(label(c) for c in group if c is not trusted)
        if tied:
            reason = f"reliability tied, so the newest document ({by_id[trusted.source_id].timestamp}) wins"
        else:
            reason = "highest source reliability"
        conflicts.append(
            Conflict(
                field=field,
                claim_ids=[c.claim_id for c in group],
                gap_pct=round(gap, 1),
                trusted_claim_id=trusted.claim_id,
                resolution=f"trusted {label(trusted)}: {reason} (others: {others})",
            )
        )
    return conflicts


def find_missing(claims: list[Claim]) -> list[str]:
    """Required fields that no verified claim covers."""
    covered = set(_by_field(claims))
    return [f for f in REQUIRED_FIELDS if f not in covered]


# --- the value each field takes --------------------------------------------
def resolve_fields(claims: list[Claim], conflicts: list[Conflict], weights: dict[str, float]) -> dict[str, ResolvedField]:
    """One value per covered field.

    Conflict: the trusted claim's value. No conflict: the reliability-weighted
    mean of the agreeing claims. A field is 'confirmed' when at least two
    different sources are within the allowed gap of the value used.
    """
    trusted_by_field = {c.field: c.trusted_claim_id for c in conflicts}
    resolved: dict[str, ResolvedField] = {}
    for field, group in _by_field(claims).items():
        if field in trusted_by_field:
            used = [c for c in group if c.claim_id == trusted_by_field[field]]
        else:
            used = group
        total = sum(weights[c.source_id] for c in used)
        if total > 0:
            value = sum(float(c.value) * weights[c.source_id] for c in used) / total
        else:
            value = sum(float(c.value) for c in used) / len(used)
        agreeing = [c for c in group if gap_pct(float(c.value), value) <= CONFLICT_GAP_PCT]
        resolved[field] = ResolvedField(
            value=value,
            claim_ids=[c.claim_id for c in used],
            agreeing_claim_ids=[c.claim_id for c in agreeing],
            confirmed=len({c.source_id for c in agreeing}) >= 2,
        )
    return resolved
