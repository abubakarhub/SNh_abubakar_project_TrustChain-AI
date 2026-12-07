from __future__ import annotations

import pytest

from tests.helpers import claim, factor, trace
from trustchain.feedback import (
    agreement_votes,
    apply_outcome,
    claim_pushes,
    correct_decision,
    lean_was_correct,
    make_outcome,
)


@pytest.fixture
def outcome_rule(monkeypatch):
    """Turn on the outcome rule, which is off in policy v1."""
    monkeypatch.setattr("trustchain.config.OUTCOME_UPDATES", True)

CLAIMS = [
    claim("c1", "monthly_income", 100_000, "s4"),  # employer letter
    claim("c2", "monthly_debt_payments", 20_000, "s2"),  # credit report
    claim("c3", "credit_score", 600, "s2"),  # credit report
]
FACTORS = [
    factor("debt_to_income", +1.5, ["c1", "c2"]),  # both pushed towards approve
    factor("credit_score", -1.0, ["c3"]),  # pushed towards reject
    factor("verification_strength", +0.2, ["c2"]),
]


def test_claim_pushes_split_each_factor_equally_and_add_up():
    assert claim_pushes(trace("approve", CLAIMS, FACTORS)) == {"c1": 0.75, "c2": 0.95, "c3": -1.0}


def test_every_source_type_starts_at_the_prior(store):
    assert store.beta_params() == {
        "application_form": (8, 2),
        "credit_report": (8, 2),
        "bank_statement": (8, 2),
        "employer_letter": (8, 2),
    }
    assert set(store.reliability().values()) == {0.8}


def test_correct_decision():
    assert correct_decision("repaid") == "approve"
    assert correct_decision("defaulted") == "reject"


def test_wrong_approval_penalises_the_sources_that_pushed_for_it(store, outcome_rule):
    """Approved, then defaulted: c1 and c2 pushed the wrong way, c3 pushed the right way."""
    result = apply_outcome(trace("approve", CLAIMS, FACTORS), "defaulted", store)
    assert result.outcome.was_correct is False
    assert result.outcome.correct_decision == "reject"
    params = store.beta_params()
    assert params["employer_letter"] == (8, 3)  # c1 misled
    assert params["credit_report"] == (9, 3)  # c2 misled, c3 helped
    assert params["bank_statement"] == (8, 2)  # not involved
    assert store.reliability()["employer_letter"] == pytest.approx(8 / 11, abs=1e-4)


def test_correct_approval_rewards_the_sources_that_pushed_for_it(store, outcome_rule):
    result = apply_outcome(trace("approve", CLAIMS, FACTORS), "repaid", store)
    assert result.outcome.was_correct is True
    params = store.beta_params()
    assert params["employer_letter"] == (9, 2)
    assert params["credit_report"] == (9, 3)  # c2 helped, c3 pushed against the right verdict


def test_referred_cases_get_no_outcome_update_but_are_logged(store, outcome_rule):
    result = apply_outcome(trace("refer", CLAIMS, FACTORS, p_approve=0.6), "defaulted", store)
    assert result.outcome.was_correct is None
    assert set(store.reliability().values()) == {0.8}
    history = store.reliability_history()
    assert len(history) == 4  # one row per source type
    assert {row["step"] for row in history} == {1}


def test_history_gets_one_step_per_outcome(store, outcome_rule):
    apply_outcome(trace("approve", CLAIMS, FACTORS), "defaulted", store)
    apply_outcome(trace("approve", CLAIMS, FACTORS), "defaulted", store)
    employer = [row["reliability"] for row in store.reliability_history() if row["source_type"] == "employer_letter"]
    assert employer == [pytest.approx(8 / 11, abs=1e-4), pytest.approx(8 / 12, abs=1e-4)]


def test_claims_that_did_not_move_the_score_are_not_judged(store, outcome_rule):
    factors = [factor("debt_to_income", +1.0, ["c1"]), factor("credit_score", 0.0, ["c3"])]
    apply_outcome(trace("approve", CLAIMS, factors), "defaulted", store)
    assert store.beta_params()["credit_report"] == (8, 2)


def test_lean_is_defined_for_referred_cases():
    referred = trace("refer", CLAIMS, FACTORS, p_approve=0.6)
    assert lean_was_correct(referred, "repaid") is True
    assert lean_was_correct(referred, "defaulted") is False
    assert make_outcome(referred, "repaid").was_correct is None


# --- the agreement rule (on by default) ---------------------------------------
INCOME_THREE = [
    claim("c1", "monthly_income", 60_000, "s1"),  # application form
    claim("c2", "monthly_income", 60_500, "s3"),  # bank statement, agrees
    claim("c3", "monthly_income", 84_000, "s4"),  # employer letter, inflated by 40%
]
INCOME_FACTORS = [factor("debt_to_income", +1.0, ["c3"])]


def test_the_outcome_rule_is_off_by_default(store):
    """Approved and repaid: the outcome rule would reward the inflated letter. By default it does not."""
    apply_outcome(trace("approve", INCOME_THREE, INCOME_FACTORS), "repaid", store)
    assert all(u.rule == "agreement" for u in apply_outcome(
        trace("approve", INCOME_THREE, INCOME_FACTORS), "repaid", store).outcome.reliability_updates)


def test_a_claim_that_contradicts_two_agreeing_documents_loses_trust(store):
    result = apply_outcome(trace("approve", INCOME_THREE, INCOME_FACTORS), "repaid", store)
    params = store.beta_params()
    assert params["employer_letter"] == (8, 3)  # contradicted the other two
    # c1's "others" are c2 and the inflated c3, which disagree: no consensus, so c1 is not judged (same for c2).
    assert params["application_form"] == (8, 2)
    assert params["bank_statement"] == (8, 2)
    assert params["credit_report"] == (8, 2)  # stated nothing on this field
    updates = result.outcome.reliability_updates
    assert [(u.claim_id, u.helped) for u in updates] == [("c3", False)]
    assert "contradicts" in updates[0].reason


def test_documents_that_all_agree_each_gain_trust(store):
    agreeing = INCOME_THREE[:2] + [claim("c3", "monthly_income", 60_200, "s4")]
    apply_outcome(trace("approve", agreeing, INCOME_FACTORS), "defaulted", store)
    params = store.beta_params()
    assert params["application_form"] == params["bank_statement"] == params["employer_letter"] == (9, 2)


def test_the_agreement_rule_also_learns_from_referred_cases(store):
    apply_outcome(trace("refer", INCOME_THREE, INCOME_FACTORS, p_approve=0.6), "repaid", store)
    assert store.beta_params()["employer_letter"] == (8, 3)


def test_the_agreement_rule_does_not_depend_on_the_outcome(store):
    repaid = agreement_votes(trace("approve", INCOME_THREE, INCOME_FACTORS))
    apply_outcome(trace("approve", INCOME_THREE, INCOME_FACTORS), "defaulted", store)
    assert [(u.claim_id, u.helped) for u in repaid] == [(u.claim_id, u.helped) for u in agreement_votes(
        trace("approve", INCOME_THREE, INCOME_FACTORS))]
    assert store.beta_params()["employer_letter"] == (8, 3)


def test_two_documents_are_not_enough_for_a_consensus(store):
    two = INCOME_THREE[1:]  # bank and employer letter disagree, but who is right?
    assert agreement_votes(trace("approve", two, INCOME_FACTORS)) == []


def test_no_consensus_when_the_other_documents_disagree_with_each_other():
    spread = [
        claim("c1", "monthly_income", 40_000, "s1"),
        claim("c2", "monthly_income", 60_000, "s3"),
        claim("c3", "monthly_income", 80_000, "s4"),
    ]
    assert agreement_votes(trace("approve", spread, INCOME_FACTORS)) == []


def test_unverified_claims_are_not_counted():
    claims = INCOME_THREE[:2] + [claim("c3", "monthly_income", 84_000, "s4", verified=False)]
    assert agreement_votes(trace("approve", claims, INCOME_FACTORS)) == []


def test_a_stale_document_is_not_judged_but_still_counts_as_a_witness():
    stale_bank = [
        claim("c1", "monthly_income", 60_000, "s1"),
        claim("c2", "monthly_income", 48_000, "s3"),  # old statement, older salary
        claim("c3", "monthly_income", 60_400, "s4"),
    ]
    t = trace("approve", stale_bank, INCOME_FACTORS)
    for s in t.sources:
        s.stale = s.source_id == "s3"
    votes = agreement_votes(t)
    assert "c2" not in {u.claim_id for u in votes}
