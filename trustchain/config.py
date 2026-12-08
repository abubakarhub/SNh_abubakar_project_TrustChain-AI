"""Paths and every tunable number of the policy, in one place.

Nothing here is a result. These are the documented inputs of policy v1.
"""
from __future__ import annotations

import os
from pathlib import Path

AUTHOR = "Abubakar Siddiqui"
DATA_NOTICE = "All applicant data is simulated."

# --- paths -----------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CASES_DIR = DATA_DIR / "cases"
RESULTS_DIR = ROOT / "results"
DEMO_STATE_DIR = DATA_DIR / "demo"  # a ready-made learned state, copied in on hosts with a read-only disk

# Where the app writes (database, traces, LLM cache, experiment results). Locally that is data/ and
# results/. On a host whose project folder is read-only (Vercel), set TRUSTCHAIN_STATE_DIR, or let it
# default to /tmp/trustchain there; trustchain/api.py then seeds it from DEMO_STATE_DIR.
_state = os.getenv("TRUSTCHAIN_STATE_DIR", "").strip() or ("/tmp/trustchain" if os.getenv("VERCEL") else "")
STATE_DIR = Path(_state) if _state else None
CACHE_DIR = (STATE_DIR or DATA_DIR) / "cache"
TRACES_DIR = (STATE_DIR or DATA_DIR) / "traces"
DB_PATH = (STATE_DIR or DATA_DIR) / "trustchain.db"
METRICS_PATH = (STATE_DIR or RESULTS_DIR) / "metrics.json"
README_PATH = ROOT / "README.md"
WEB_DIST = ROOT / "web" / "dist"  # the built web interface, served by trustchain/api.py

# --- experiment defaults ---------------------------------------------------
DEFAULT_SEED = 7
DEFAULT_N_CASES = 40
FEEDBACK_SHARE = 25 / 40  # 25 feedback cases and 15 held-out when n = 40

# --- vocabulary ------------------------------------------------------------
POLICY_VERSION = "v1"
SOURCE_TYPES = ("application_form", "credit_report", "bank_statement", "employer_letter")
REQUIRED_FIELDS = (
    "monthly_income",
    "monthly_debt_payments",
    "credit_score",
    "employment_months",
    "loan_amount",
    "existing_defaults",
)

# --- conflicts -------------------------------------------------------------
CONFLICT_GAP_PCT = 15.0  # two claims on one field conflict above this gap
STALE_AFTER_DAYS = 120  # a document this much older than the newest one is stale
STALE_DISCOUNT = 0.5  # a stale document counts at half its source type's reliability

# --- scoring: score = sum(weight * signal), p_approve = logistic(score) -----
# Each signal is clipped to [-1, 1]; positive pushes towards approve.
WEIGHTS = {
    "debt_to_income": 3.0,
    "credit_score": 2.5,
    "employment_stability": 1.0,
    "verification_strength": 0.8,
}
DTI_NEUTRAL = 0.40  # signal = (0.40 - dti) / 0.40
CREDIT_NEUTRAL = 680  # signal = (score - 680) / 200
CREDIT_SPAN = 200
CREDIT_MIN, CREDIT_MAX = 300, 900  # used only to show a 0-1 normalised value
EMPLOYMENT_NEUTRAL_MONTHS = 36  # signal = (min(months, 120) - 36) / 84
EMPLOYMENT_CAP_MONTHS = 120
# verification_strength: signal = share of required fields confirmed by 2+ sources (0 to 1)

# Which extracted fields feed which factor (used by scoring and attribution).
FACTOR_FIELDS = {
    "debt_to_income": ("monthly_income", "monthly_debt_payments"),
    "credit_score": ("credit_score",),
    "employment_stability": ("employment_months",),
}

# --- decision --------------------------------------------------------------
APPROVE_AT = 0.65
REJECT_AT = 0.35
MIN_CONFIDENCE = 0.60
CONFLICT_PENALTY = 0.15  # evidence quality loses 15% per conflict

# --- feedback and calibration ----------------------------------------------
PRIOR_ALPHA = 8.0  # every source type starts at Beta(8, 2), reliability 0.80
PRIOR_BETA = 2.0
AGREEMENT_MIN_SOURCES = 3  # the agreement rule needs a claim plus 2+ other documents on the same field
# The older outcome rule (did each claim push towards the verdict that turned out right?) is off in
# policy v1: most loans are repaid, so it rewards a source that inflates income. Outcomes still drive
# calibration and error attribution. Turn it on with: python -m trustchain.evaluate --outcome-rule
OUTCOME_UPDATES = False
MIN_OUTCOMES_FOR_CALIBRATION = 10
PLATT_C = 1000.0  # inverse penalty of the calibration fit; large = effectively unpenalised

# --- error attribution -----------------------------------------------------
UNRELIABLE_BELOW = 0.60
THRESHOLD_BAND = 0.10
TOP_FACTORS = ("debt_to_income", "credit_score")  # the two heaviest factors
