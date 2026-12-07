"""Confidence: a raw score from the evidence, then Platt calibration.

Raw confidence = decision margin x evidence quality. Calibration learns, from
past cases with known outcomes, how often a given raw confidence was actually
right, and maps raw confidence to that probability.
"""
from __future__ import annotations

import math

from pydantic import BaseModel

from trustchain.config import CONFLICT_PENALTY, MIN_OUTCOMES_FOR_CALIBRATION, PLATT_C


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def evidence_quality(coverage: float, mean_reliability: float, n_conflicts: int) -> float:
    """coverage x mean source reliability x (1 - 0.15 per conflict), clipped to [0, 1]."""
    return _clip01(coverage * mean_reliability * (1 - CONFLICT_PENALTY * n_conflicts))


def raw_confidence(p_approve: float, coverage: float, mean_reliability: float, n_conflicts: int) -> float:
    """Decision margin (how far p_approve is from 0.5) x evidence quality."""
    margin = abs(p_approve - 0.5) * 2
    return round(_clip01(margin * evidence_quality(coverage, mean_reliability, n_conflicts)), 4)


class Calibrator(BaseModel):
    """Platt scaling: calibrated = logistic(a * raw + b), fitted on n past cases."""

    a: float
    b: float
    n: int

    def apply(self, raw: float) -> float:
        return round(1.0 / (1.0 + math.exp(-(self.a * raw + self.b))), 4)

    def describe(self) -> str:
        return f"platt(a={self.a:.3f}, b={self.b:.3f}, fitted on {self.n} outcomes)"


def fit_calibrator(pairs: list[tuple[float, bool]]) -> Calibrator | None:
    """Fit Platt scaling on (raw_confidence, was_correct) pairs.

    Returns None (meaning: keep raw confidence) with fewer than 10 outcomes, or
    when every past case was right or every one was wrong, because a logistic
    regression cannot be fitted on a single class.
    """
    if len(pairs) < MIN_OUTCOMES_FOR_CALIBRATION:
        return None
    labels = [int(correct) for _, correct in pairs]
    if len(set(labels)) < 2:
        return None
    from sklearn.linear_model import LogisticRegression

    # Platt scaling is a plain (unpenalised) logistic fit. scikit-learn's default penalty
    # (C=1) flattens the slope when the input only spans 0-1, so it is switched off in
    # practice with a large C; the tiny penalty left only keeps the fit finite if the
    # past cases happen to be perfectly separable.
    model = LogisticRegression(C=PLATT_C)
    model.fit([[raw] for raw, _ in pairs], labels)
    return Calibrator(a=round(float(model.coef_[0][0]), 6), b=round(float(model.intercept_[0]), 6), n=len(pairs))


def calibrate(raw: float, calibrator: Calibrator | None) -> tuple[float, str]:
    """Return (calibrated confidence, description of what was applied)."""
    if calibrator is None:
        return raw, f"identity (needs {MIN_OUTCOMES_FOR_CALIBRATION} outcomes with both right and wrong cases)"
    return calibrator.apply(raw), calibrator.describe()
