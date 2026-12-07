from __future__ import annotations

import pytest

from trustchain.confidence import Calibrator, calibrate, evidence_quality, fit_calibrator, raw_confidence
from trustchain.config import WEIGHTS
from trustchain.conflicts import ResolvedField
from trustchain.scoring import build_factors, decide, lean, logistic, policy_record, score_factors


def field(value: float, claim_ids: list[str], confirmed: bool = False) -> ResolvedField:
    return ResolvedField(value=value, claim_ids=claim_ids, agreeing_claim_ids=claim_ids, confirmed=confirmed)


def by_name(factors):
    return {f.name: f for f in factors}


def test_factor_values_and_contributions_follow_the_documented_formulas():
    resolved = {
        "monthly_income": field(100_000, ["c1", "c2"], confirmed=True),
        "monthly_debt_payments": field(20_000, ["c3"]),
        "credit_score": field(780, ["c4"]),
        "employment_months": field(78, ["c5"]),
    }
    f = by_name(build_factors(resolved))

    assert f["debt_to_income"].value == pytest.approx(0.20)
    assert f["debt_to_income"].signal == pytest.approx(0.5)  # (0.40 - 0.20) / 0.40
    assert f["debt_to_income"].contribution == pytest.approx(1.5)  # weight 3.0
    assert f["debt_to_income"].based_on == ["c1", "c2", "c3"]

    assert f["credit_score"].value == pytest.approx(0.8)  # (780 - 300) / 600
    assert f["credit_score"].signal == pytest.approx(0.5)  # (780 - 680) / 200
    assert f["credit_score"].contribution == pytest.approx(1.25)

    assert f["employment_stability"].signal == pytest.approx(0.5)  # (78 - 36) / 84
    assert f["employment_stability"].contribution == pytest.approx(0.5)

    assert f["verification_strength"].value == pytest.approx(1 / 6, abs=1e-4)  # one of six fields confirmed
    assert f["verification_strength"].based_on == ["c1", "c2"]


def test_score_is_the_sum_of_contributions_and_p_is_its_logistic():
    factors = build_factors(
        {
            "monthly_income": field(100_000, ["c1"]),
            "monthly_debt_payments": field(20_000, ["c2"]),
            "credit_score": field(780, ["c3"]),
            "employment_months": field(78, ["c4"]),
        }
    )
    score, p_approve = score_factors(factors)
    assert score == pytest.approx(sum(f.contribution for f in factors))
    assert score == pytest.approx(3.25)
    assert p_approve == pytest.approx(logistic(3.25), abs=1e-4)


def test_signals_are_clipped():
    f = by_name(
        build_factors(
            {
                "monthly_income": field(10_000, ["c1"]),
                "monthly_debt_payments": field(50_000, ["c2"]),  # debt-to-income 5.0
                "credit_score": field(300, ["c3"]),
                "employment_months": field(600, ["c4"]),
            }
        )
    )
    assert f["debt_to_income"].signal == -1
    assert f["credit_score"].signal == -1
    assert f["employment_stability"].signal == 1
    assert all(abs(x.contribution) <= WEIGHTS[x.name] for x in f.values())


def test_missing_inputs_give_a_zero_contribution_and_a_note():
    f = by_name(build_factors({"monthly_income": field(80_000, ["c1"])}))
    assert f["debt_to_income"].contribution == 0
    assert f["debt_to_income"].based_on == []
    assert "monthly_debt_payments missing" in f["debt_to_income"].note
    assert f["credit_score"].contribution == 0
    assert "credit_score missing" in f["credit_score"].note


@pytest.mark.parametrize(
    ("p_approve", "confidence", "expected"),
    [
        (0.65, 0.60, "approve"),
        (0.90, 0.59, "refer"),  # clear score, weak evidence
        (0.64, 0.95, "refer"),  # strong evidence, unclear score
        (0.35, 0.60, "reject"),
        (0.10, 0.59, "refer"),
        (0.50, 0.99, "refer"),
    ],
)
def test_decide(p_approve, confidence, expected):
    assert decide(p_approve, confidence) == expected


@pytest.mark.parametrize(
    ("p_approve", "confidence", "held", "applied"),
    [
        (0.90, 0.80, [True, False, True], "approve: "),
        (0.10, 0.80, [False, True, True], "reject: "),
        (0.50, 0.80, [False, False, True], "refer: the approval score is between"),
        (0.90, 0.30, [True, False, False], "refer: confidence is below"),
        (0.50, 0.30, [False, False, False], "refer: the approval score is between the reject and approve cut-offs and confidence"),
    ],
)
def test_policy_record_states_each_constraint_and_the_rule_applied(p_approve, confidence, held, applied):
    record = policy_record(p_approve, confidence)
    assert [check.passed for check in record.checks] == held
    assert record.applied.startswith(applied)
    assert record.applied.split(":")[0] == decide(p_approve, confidence)  # never disagrees with the decision
    assert [check.actual for check in record.checks] == [p_approve, p_approve, confidence]
    assert record.thresholds["approve_at"] == 0.65
    assert record.thresholds["reject_at"] == 0.35
    assert record.thresholds["min_confidence"] == 0.60
    assert record.weights == WEIGHTS


def test_lean():
    assert lean(0.5) == "approve"
    assert lean(0.49) == "reject"


def test_raw_confidence_is_margin_times_evidence_quality():
    assert evidence_quality(1.0, 0.8, 1) == pytest.approx(0.8 * 0.85)
    assert raw_confidence(0.9, 1.0, 0.8, 1) == pytest.approx(0.8 * 0.8 * 0.85, abs=1e-4)
    assert raw_confidence(0.1, 1.0, 0.8, 1) == raw_confidence(0.9, 1.0, 0.8, 1)  # symmetric
    assert raw_confidence(0.5, 1.0, 1.0, 0) == 0  # no margin, no confidence
    assert raw_confidence(0.9, 5 / 6, 0.8, 0) < raw_confidence(0.9, 1.0, 0.8, 0)  # a missing field lowers it
    assert evidence_quality(1.0, 0.8, 7) == 0  # many conflicts clip to zero


def test_no_calibration_before_ten_outcomes():
    pairs = [(0.2, False), (0.8, True)] * 4  # 8 outcomes
    assert fit_calibrator(pairs) is None
    assert calibrate(0.42, None)[0] == 0.42


def test_no_calibration_when_every_past_case_was_right():
    assert fit_calibrator([(0.5, True)] * 12) is None


def test_platt_calibration_learns_that_higher_raw_confidence_is_right_more_often():
    pairs = [(0.1, False)] * 6 + [(0.2, True)] * 2 + [(0.8, True)] * 6 + [(0.7, False)] * 2
    calibrator = fit_calibrator(pairs)
    assert isinstance(calibrator, Calibrator)
    assert calibrator.n == 16
    assert calibrator.a > 0
    assert calibrator.apply(0.8) > calibrator.apply(0.1)
    value, description = calibrate(0.8, calibrator)
    assert 0 < value < 1
    assert description.startswith("platt(")
