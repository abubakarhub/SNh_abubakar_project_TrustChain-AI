from __future__ import annotations

from tests.helpers import PRIOR, claim, factor, trace
from trustchain.attribution import attribute, rank_misleading_claims, trusted_the_outlier
from trustchain.feedback import make_outcome
from trustchain.schemas import Conflict

INCOME_CLAIMS = [
    claim("c1", "monthly_income", 80_000, "s1"),
    claim("c2", "monthly_income", 81_000, "s3"),
    claim("c3", "monthly_income", 115_000, "s4"),
    claim("c4", "monthly_debt_payments", 30_000, "s2"),
    claim("c5", "credit_score", 640, "s2"),
]


def income_conflict(trusted: str) -> Conflict:
    return Conflict(field="monthly_income", claim_ids=["c1", "c2", "c3"], gap_pct=30.4, trusted_claim_id=trusted, resolution="test")


def wrong_approval(p_approve: float = 0.95, trusted: str | None = "c3", missing: list[str] | None = None):
    """Approved on the employer letter's income, then the loan defaulted."""
    factors = [factor("debt_to_income", +2.0, ["c3"]), factor("credit_score", -0.5, ["c5"])]
    conflicts = [income_conflict(trusted)] if trusted else []
    t = trace("approve", INCOME_CLAIMS, factors, p_approve=p_approve, conflicts=conflicts, missing=missing)
    t.outcome = make_outcome(t, "defaulted")
    return t


def test_no_attribution_for_correct_or_referred_decisions():
    correct = trace("approve", INCOME_CLAIMS, [factor("debt_to_income", 1.0, ["c1"])])
    correct.outcome = make_outcome(correct, "repaid")
    assert attribute(correct, PRIOR) is None

    referred = trace("refer", INCOME_CLAIMS, [factor("debt_to_income", 1.0, ["c1"])])
    referred.outcome = make_outcome(referred, "defaulted")
    assert attribute(referred, PRIOR) is None

    assert attribute(trace("approve", INCOME_CLAIMS, []), PRIOR) is None  # outcome unknown


def test_misleading_claims_are_ranked_by_push_in_the_wrong_direction():
    factors = [
        factor("debt_to_income", +2.0, ["c3", "c4"]),
        factor("employment_stability", +0.4, ["c1"]),
        factor("credit_score", -0.5, ["c5"]),  # pushed towards reject: not misleading for a wrong approval
    ]
    t = trace("approve", INCOME_CLAIMS, factors)
    ranked = rank_misleading_claims(t)
    assert [(m.claim_id, m.push) for m in ranked] == [("c3", 1.0), ("c4", 1.0), ("c1", 0.4)]
    assert ranked[0].source_type == "employer_letter"

    rejected = trace("reject", INCOME_CLAIMS, factors, p_approve=0.1)
    assert [(m.claim_id, m.push) for m in rank_misleading_claims(rejected)] == [("c5", 0.5)]


def test_rule_1_unreliable_source():
    result = attribute(wrong_approval(), {**PRIOR, "employer_letter": 0.55})
    assert result.cause == "unreliable_source"
    assert result.misleading_claims[0].claim_id == "c3"
    assert "employer_letter" in result.detail


def test_rule_2_conflict_resolved_wrongly():
    """Reliability still looks fine, but the trusted claim was the outlier."""
    result = attribute(wrong_approval(), PRIOR)
    assert result.cause == "conflict_resolved_wrongly"


def test_trusted_the_outlier_needs_a_real_consensus():
    assert trusted_the_outlier(wrong_approval(trusted="c3"), "monthly_income") is True
    assert trusted_the_outlier(wrong_approval(trusted="c1"), "monthly_income") is False  # c2 agrees with c1
    assert trusted_the_outlier(wrong_approval(trusted=None), "monthly_income") is False  # no conflict
    two = trace(
        "approve",
        [INCOME_CLAIMS[1], INCOME_CLAIMS[2]],
        [factor("debt_to_income", 1.0, ["c3"])],
        conflicts=[Conflict(field="monthly_income", claim_ids=["c2", "c3"], gap_pct=29.6, trusted_claim_id="c3", resolution="test")],
    )
    assert trusted_the_outlier(two, "monthly_income") is False  # two claims: no consensus exists


def test_rule_3_missing_information():
    result = attribute(wrong_approval(trusted=None, missing=["credit_score", "loan_amount"]), PRIOR)
    assert result.cause == "missing_information"
    assert "credit_score" in result.detail
    assert "loan_amount" not in result.detail  # loan_amount feeds no top factor


def test_rule_4_policy_threshold():
    result = attribute(wrong_approval(p_approve=0.70, trusted=None), PRIOR)
    assert result.cause == "policy_threshold"


def test_rule_5_policy_weights_is_the_fallback():
    result = attribute(wrong_approval(p_approve=0.95, trusted=None, missing=["loan_amount"]), PRIOR)
    assert result.cause == "policy_weights"


def test_rules_are_checked_in_order():
    everything = wrong_approval(p_approve=0.70, trusted="c3", missing=["credit_score"])
    assert attribute(everything, {**PRIOR, "employer_letter": 0.5}).cause == "unreliable_source"
    assert attribute(everything, PRIOR).cause == "conflict_resolved_wrongly"
