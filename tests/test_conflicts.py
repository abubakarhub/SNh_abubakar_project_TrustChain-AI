from __future__ import annotations

import pytest

from tests.helpers import PRIOR, claim, source
from trustchain.conflicts import (
    find_conflicts,
    find_missing,
    gap_pct,
    missing_documents,
    resolve_fields,
    source_weights,
    stale_source_ids,
)


def test_gap_pct_matches_the_formula():
    assert gap_pct(85_000, 110_000) == pytest.approx(22.727, abs=0.001)
    assert gap_pct(110_000, 85_000) == gap_pct(85_000, 110_000)
    assert gap_pct(0, 0) == 0


def test_gap_of_exactly_15_is_not_a_conflict():
    sources = [source("s1"), source("s3")]
    claims = [claim("c1", "monthly_income", 100_000, "s1"), claim("c2", "monthly_income", 85_000, "s3")]
    assert find_conflicts(claims, sources, PRIOR) == []


def test_conflict_is_found_and_the_most_reliable_source_is_trusted():
    sources = [source("s3"), source("s4")]
    claims = [claim("c1", "monthly_income", 80_000, "s3"), claim("c2", "monthly_income", 116_000, "s4")]
    reliability = {**PRIOR, "employer_letter": 0.55}
    (conflict,) = find_conflicts(claims, sources, reliability)
    assert conflict.field == "monthly_income"
    assert conflict.claim_ids == ["c1", "c2"]
    assert conflict.gap_pct == pytest.approx(31.0, abs=0.1)
    assert conflict.trusted_claim_id == "c1"
    assert "highest source reliability" in conflict.resolution


def test_tied_reliability_is_broken_by_the_newest_document():
    sources = [source("s3", "2026-09-20"), source("s4", "2026-10-02")]
    claims = [claim("c1", "monthly_income", 80_000, "s3"), claim("c2", "monthly_income", 116_000, "s4")]
    (conflict,) = find_conflicts(claims, sources, PRIOR)
    assert conflict.trusted_claim_id == "c2"
    assert "newest document" in conflict.resolution


def test_stale_document_is_flagged_and_loses_a_tie():
    sources = [source("s1", "2026-10-01"), source("s3", "2025-12-01")]
    assert stale_source_ids(sources) == {"s3"}
    assert source_weights(sources, PRIOR) == {"s1": 0.8, "s3": 0.4}
    claims = [claim("c1", "monthly_income", 100_000, "s1"), claim("c2", "monthly_income", 70_000, "s3")]
    (conflict,) = find_conflicts(claims, sources, PRIOR)
    assert conflict.trusted_claim_id == "c1"


def test_missing_lists_fields_without_a_verified_claim():
    claims = [
        claim("c1", "monthly_income", 80_000, "s1"),
        claim("c2", "credit_score", 700, "s2", verified=False),  # quote not found: does not count
    ]
    assert find_missing(claims) == [
        "monthly_debt_payments",
        "credit_score",
        "employment_months",
        "loan_amount",
        "existing_defaults",
    ]


def test_missing_documents():
    assert missing_documents([source("s1"), source("s3")]) == ["credit_report", "employer_letter"]


def test_unverified_claims_never_create_conflicts_or_values():
    sources = [source("s1"), source("s4")]
    claims = [
        claim("c1", "monthly_income", 80_000, "s1"),
        claim("c2", "monthly_income", 150_000, "s4", verified=False),
    ]
    assert find_conflicts(claims, sources, PRIOR) == []
    resolved = resolve_fields(claims, [], source_weights(sources, PRIOR))
    assert resolved["monthly_income"].value == 80_000
    assert resolved["monthly_income"].claim_ids == ["c1"]


def test_agreeing_claims_are_averaged_by_reliability_and_confirmed():
    sources = [source("s1"), source("s3")]
    claims = [claim("c1", "monthly_income", 80_000, "s1"), claim("c2", "monthly_income", 84_000, "s3")]
    weights = {"s1": 0.9, "s3": 0.3}
    field = resolve_fields(claims, [], weights)["monthly_income"]
    assert field.value == pytest.approx((80_000 * 0.9 + 84_000 * 0.3) / 1.2)
    assert field.claim_ids == ["c1", "c2"]
    assert field.confirmed is True


def test_conflicted_field_uses_only_the_trusted_claim():
    sources = [source("s1", "2026-10-01"), source("s3", "2026-09-20"), source("s4", "2026-10-03")]
    claims = [
        claim("c1", "monthly_income", 80_000, "s1"),
        claim("c2", "monthly_income", 81_000, "s3"),
        claim("c3", "monthly_income", 115_000, "s4"),
    ]
    conflicts = find_conflicts(claims, sources, PRIOR)
    field = resolve_fields(claims, conflicts, source_weights(sources, PRIOR))["monthly_income"]
    assert field.value == 115_000  # the newest document won the tie
    assert field.claim_ids == ["c3"]
    assert field.confirmed is False  # nobody else agrees with the trusted claim

    learned = {**PRIOR, "employer_letter": 0.5}
    conflicts = find_conflicts(claims, sources, learned)
    field = resolve_fields(claims, conflicts, source_weights(sources, learned))["monthly_income"]
    assert field.value == 80_000  # application form: most reliable, and newer than the bank statement
    assert field.confirmed is True  # the bank statement agrees with it
