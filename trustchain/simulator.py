"""Case generator: simulated applicant files with a hidden ground truth.

Run:  python -m trustchain.simulator --n 40 --seed 7

Each case gets a true profile, a true default probability, a sampled outcome
and four text documents written from the profile. Problems are planted on
purpose (an inflated employer letter, a missing document, a stale bank
statement) so the pipeline has something to catch.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from trustchain.config import CASES_DIR, DEFAULT_N_CASES, DEFAULT_SEED
from trustchain.schemas import Case, CaseFile, GroundTruth, Source

# Planted problem rates (from the project brief).
P_EMPLOYER_INFLATES = 0.40
INFLATION_RANGE = (1.20, 1.50)
P_MISSING_DOCUMENT = 0.20
P_STALE_BANK_STATEMENT = 0.10

# Fixed source ids, so "s4" is always the employer letter.
SOURCE_IDS = {
    "application_form": "s1",
    "credit_report": "s2",
    "bank_statement": "s3",
    "employer_letter": "s4",
}

FIRST_NAMES = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Isha", "Vikram", "Ananya",
               "Arjun", "Sana", "Nikhil", "Pooja", "Imran", "Kavya", "Dev", "Tara"]
LAST_NAMES = ["Sharma", "Iyer", "Khan", "Patel", "Reddy", "Das", "Mehta", "Nair",
              "Singh", "Joshi", "Bose", "Kulkarni"]
EMPLOYERS = ["Lumen Textiles", "Northway Logistics", "Brightleaf Foods", "Kestrel Software",
             "Orchid Pharma", "Summit Retail", "Harbour Engineering", "Pinecrest Schools"]
ROLES = ["Accounts Executive", "Operations Lead", "Software Engineer", "Sales Manager",
         "Lab Technician", "Store Supervisor", "Site Engineer", "Teacher"]
PURPOSES = ["home renovation", "a two-wheeler", "medical expenses", "a family wedding",
            "education fees", "debt consolidation"]


# --- ground truth ----------------------------------------------------------
def true_default_probability(profile: dict[str, float]) -> float:
    """Logistic function of debt-to-income, credit score and employment months."""
    dti = profile["monthly_debt_payments"] / profile["monthly_income"]
    months = min(profile["employment_months"], 120)
    z = (
        8.0 * (dti - 0.40)
        - 0.015 * (profile["credit_score"] - 680)
        - 0.015 * (months - 48)
        - 0.3
    )
    return 1.0 / (1.0 + math.exp(-z))


def _sample_profile(rng: random.Random) -> dict[str, float]:
    income = int(round(rng.uniform(25_000, 150_000), -3))
    dti = rng.uniform(0.10, 0.70)
    debt = int(round(income * dti, -2))
    credit_score = max(420, min(880, int(rng.gauss(690, 85))))
    employment_months = rng.randint(3, 180)
    loan_amount = int(round(income * rng.uniform(4, 18), -4))
    if credit_score < 580:
        defaults = rng.choice([1, 1, 2, 3])
    elif credit_score < 660:
        defaults = rng.choice([0, 0, 1])
    else:
        defaults = rng.choice([0, 0, 0, 0, 1])
    return {
        "monthly_income": income,
        "monthly_debt_payments": debt,
        "credit_score": credit_score,
        "employment_months": employment_months,
        "loan_amount": loan_amount,
        "existing_defaults": defaults,
    }


# --- text helpers ----------------------------------------------------------
def _indian(n: int) -> str:
    """1234567 -> 12,34,567 (Indian digit grouping)."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def _western(n: int) -> str:
    return f"{n:,}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _duration(months: int, joiner: str = " ") -> str:
    """40 -> '3 years 4 months' (or '3 years and 4 months')."""
    years, rem = divmod(months, 12)
    if years == 0:
        return _plural(rem, "month")
    if rem == 0:
        return _plural(years, "year")
    return f"{_plural(years, 'year')}{joiner}{_plural(rem, 'month')}"


def _lakh(n: int) -> str:
    return f"{n / 100_000:.2f}".rstrip("0").rstrip(".")


# --- document templates (three wordings per document type) -----------------
def _application_form(rng: random.Random, p: dict, v: dict, when: str) -> str:
    style = rng.randrange(3)
    defaults = int(v["existing_defaults"])
    if style == 0:
        return (
            "LOAN APPLICATION FORM\n"
            f"Application ref: {p['case_id']} | Date: {when}\n"
            f"Applicant: {p['name']}\n"
            f"Requested loan amount: Rs {_indian(int(v['loan_amount']))}\n"
            f"Purpose: {p['purpose']}\n"
            f"Declared monthly income: Rs {_indian(int(v['monthly_income']))}\n"
            f"Time with current employer: {_duration(int(v['employment_months']))}\n"
            f"Previous loan defaults declared: {defaults}\n"
            "Declaration: I confirm the above is true to the best of my knowledge."
        )
    if style == 1:
        return (
            f"Personal Loan Request - {when}\n"
            f"I, {p['name']}, am applying for a loan of INR {_western(int(v['loan_amount']))} "
            f"for {p['purpose']}. My take-home income is INR {_western(int(v['monthly_income']))} "
            f"per month. I have been working at {p['employer']} for "
            f"{_duration(int(v['employment_months']), ' and ')}. "
            f"Number of past defaults on any loan: {defaults}."
        )
    return (
        f"APPLICANT DETAILS ({when})\n"
        f"Name            : {p['name']}\n"
        f"Employer        : {p['employer']}\n"
        f"Tenure (months) : {int(v['employment_months'])}\n"
        f"Monthly income  : {int(v['monthly_income'])} (INR)\n"
        f"Loan sought     : {_lakh(int(v['loan_amount']))} lakh (INR)\n"
        f"Past defaults   : {'None' if defaults == 0 else defaults}"
    )


def _credit_report(rng: random.Random, p: dict, v: dict, when: str) -> str:
    style = rng.randrange(3)
    accounts = rng.randint(1, 6)
    score = int(v["credit_score"])
    defaults = int(v["existing_defaults"])
    debt = int(v["monthly_debt_payments"])
    if style == 0:
        return (
            "CREDIT BUREAU REPORT (simulated)\n"
            f"Report date: {when}\n"
            f"Subject: {p['name']}\n"
            f"Credit score: {score} (range 300-900)\n"
            f"Accounts in default: {defaults}\n"
            f"Total monthly EMI obligations: Rs {_indian(debt)}\n"
            f"Enquiries in last 6 months: {rng.randint(0, 5)}"
        )
    if style == 1:
        return (
            f"Bureau summary for {p['name']}, generated {when}.\n"
            f"The applicant's bureau score stands at {score}. "
            f"Records show {defaults} defaulted account(s). "
            f"Existing obligations amount to INR {_western(debt)} per month "
            f"across {accounts} active accounts."
        )
    return (
        f"CONSUMER CREDIT FILE | {when}\n"
        f"SCORE ............ {score}/900\n"
        f"DEFAULTS ......... {defaults}\n"
        f"MONTHLY DEBT ..... Rs. {_western(debt)}/-\n"
        f"ACTIVE ACCOUNTS .. {accounts}"
    )


def _bank_statement(rng: random.Random, p: dict, v: dict, when: str) -> str:
    style = rng.randrange(3)
    income = int(v["monthly_income"])
    debt = int(v["monthly_debt_payments"])
    balance = int(round(income * rng.uniform(0.2, 2.5), -1))
    other = int(round(income * rng.uniform(0.1, 0.3), -1))
    if style == 0:
        return (
            "BANK STATEMENT SUMMARY\n"
            f"Account holder: {p['name']}\n"
            f"Statement period ending: {when}\n"
            f"Salary credit ({p['employer']}): Rs {_indian(income)}\n"
            f"Total EMI debits: Rs {_indian(debt)}\n"
            f"Closing balance: Rs {_indian(balance)}"
        )
    if style == 1:
        return (
            f"Statement of account for {p['name']} - month ending {when}.\n"
            f"Average monthly salary credited: INR {_western(income)}. "
            f"Loan repayments debited this month: INR {_western(debt)}. "
            f"Other debits: INR {_western(other)}. "
            f"Balance carried forward: INR {_western(balance)}."
        )
    return (
        f"ACCOUNT SUMMARY as of {when}\n"
        f"CREDITS  Salary        {income}\n"
        f"DEBITS   EMI / loans   {debt}\n"
        f"DEBITS   Utilities     {other}\n"
        f"BALANCE                {balance}"
    )


def _employer_letter(rng: random.Random, p: dict, v: dict, when: str) -> str:
    style = rng.randrange(3)
    income = int(v["monthly_income"])
    months = int(v["employment_months"])
    if style == 0:
        return (
            "TO WHOM IT MAY CONCERN\n"
            f"Date: {when}\n"
            f"This is to certify that {p['name']} is employed with {p['employer']} "
            f"as {p['role']}.\n"
            f"Net monthly salary: Rs {_indian(income)}\n"
            f"Length of service: {_duration(months)}\n"
            "This letter is issued at the employee's request."
        )
    if style == 1:
        return (
            f"{p['employer']} - Employment Verification ({when})\n"
            f"We confirm that {p['name']} has been with us for {_duration(months, ' and ')} "
            f"and currently draws a monthly salary of INR {_western(income)}."
        )
    return (
        f"SALARY CERTIFICATE | {when}\n"
        f"Employee: {p['name']}\n"
        f"Designation: {p['role']}\n"
        f"Service period: {months} months\n"
        f"Monthly take-home pay (Rs.): {_western(income)}"
    )


WRITERS = {
    "application_form": _application_form,
    "credit_report": _credit_report,
    "bank_statement": _bank_statement,
    "employer_letter": _employer_letter,
}


# --- one case --------------------------------------------------------------
def generate_case(index: int, seed: int) -> Case:
    """Build case number `index` (1-based). Same (index, seed) -> same case."""
    rng = random.Random(seed * 100_003 + index)
    case_id = f"case_{index:04d}"
    profile = _sample_profile(rng)
    p_default = true_default_probability(profile)
    outcome = "defaulted" if rng.random() < p_default else "repaid"

    person = {
        "case_id": case_id,
        "name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
        "employer": rng.choice(EMPLOYERS),
        "role": rng.choice(ROLES),
        "purpose": rng.choice(PURPOSES),
    }

    # Decide the planted problems.
    inflated = rng.random() < P_EMPLOYER_INFLATES
    inflation = rng.uniform(*INFLATION_RANGE) if inflated else 1.0
    missing = rng.choice(list(SOURCE_IDS)) if rng.random() < P_MISSING_DOCUMENT else None
    stale = rng.random() < P_STALE_BANK_STATEMENT

    income = profile["monthly_income"]
    debt = profile["monthly_debt_payments"]
    months = int(profile["employment_months"])
    wobble = min(2, months // 20)  # applicants misremember long tenures slightly

    # What each document states: the truth plus small honest noise.
    stated: dict[str, dict[str, float]] = {
        "application_form": {
            "loan_amount": profile["loan_amount"],
            "monthly_income": int(round(income * rng.uniform(0.97, 1.05), -3)),
            "employment_months": max(1, months + rng.randint(-wobble, wobble)),
            "existing_defaults": profile["existing_defaults"],
        },
        "credit_report": {
            "credit_score": profile["credit_score"],
            "existing_defaults": profile["existing_defaults"],
            "monthly_debt_payments": int(round(debt * rng.uniform(0.97, 1.03), -2)),
        },
        "bank_statement": {
            "monthly_income": int(round(income * rng.uniform(0.98, 1.02), -1)),
            "monthly_debt_payments": int(round(debt * rng.uniform(0.92, 1.05), -1)),
        },
        "employer_letter": {
            "monthly_income": int(round(income * rng.uniform(0.99, 1.01) * inflation, -2)),
            "employment_months": months,
        },
    }
    if stale:  # an old statement shows the older, lower salary and older debts
        stated["bank_statement"] = {
            "monthly_income": int(round(income * rng.uniform(0.60, 0.85), -1)),
            "monthly_debt_payments": int(round(debt * rng.uniform(0.60, 1.00), -1)),
        }

    # The application comes first; supporting documents are collected after it.
    applied = date(2026, 9, 1) + timedelta(days=rng.randint(0, 80))
    issued = {
        "application_form": applied,
        "credit_report": applied + timedelta(days=rng.randint(0, 2)),
        "bank_statement": applied - timedelta(days=rng.randint(200, 400) if stale else rng.randint(3, 30)),
        "employer_letter": applied + timedelta(days=rng.randint(1, 7)),
    }

    sources: list[Source] = []
    for source_type, source_id in SOURCE_IDS.items():
        when = issued[source_type].isoformat()
        text = WRITERS[source_type](rng, person, stated[source_type], when)  # always drawn, keeps the rng in step
        if source_type == missing:
            continue
        sources.append(Source(source_id=source_id, case_id=case_id, type=source_type, timestamp=when, text=text))

    truth = GroundTruth(
        profile=profile,
        p_default=round(p_default, 4),
        outcome=outcome,
        planted={
            "employer_income_inflated": inflated,
            "inflation_pct": round((inflation - 1) * 100, 1),
            "missing_document": missing,
            "stale_bank_statement": stale,
        },
        stated={SOURCE_IDS[t]: vals for t, vals in stated.items() if t != missing},
    )
    return Case(case_id=case_id, sources=sources, ground_truth=truth)


def generate_cases(n: int = DEFAULT_N_CASES, seed: int = DEFAULT_SEED) -> list[Case]:
    return [generate_case(i, seed) for i in range(1, n + 1)]


# --- disk ------------------------------------------------------------------
def save_cases(cases: list[Case], directory: Path = CASES_DIR) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("case_*.json"):
        old.unlink()
    for case in cases:
        path = directory / f"{case.case_id}.json"
        path.write_text(case.model_dump_json(indent=2), encoding="utf-8")


def load_case_files(directory: Path = CASES_DIR) -> list[CaseFile]:
    """Load the public part of every case. The ground truth is dropped here."""
    files = sorted(directory.glob("case_*.json"))
    return [CaseFile.model_validate_json(f.read_text(encoding="utf-8")) for f in files]


def load_ground_truth(case_id: str, directory: Path = CASES_DIR) -> GroundTruth:
    """For the evaluation and the 'record outcome' step only, never the pipeline."""
    raw = json.loads((directory / f"{case_id}.json").read_text(encoding="utf-8"))
    return GroundTruth.model_validate(raw["ground_truth"])


def summarise(cases: list[Case]) -> dict[str, int]:
    """Counts of what was actually generated (computed, not assumed)."""
    planted = [c.ground_truth.planted for c in cases]
    return {
        "cases": len(cases),
        "defaulted": sum(c.ground_truth.outcome == "defaulted" for c in cases),
        "repaid": sum(c.ground_truth.outcome == "repaid" for c in cases),
        "employer_income_inflated": sum(bool(p["employer_income_inflated"]) for p in planted),
        "missing_document": sum(p["missing_document"] is not None for p in planted),
        "stale_bank_statement": sum(bool(p["stale_bank_statement"]) for p in planted),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate simulated loan cases.")
    parser.add_argument("--n", type=int, default=DEFAULT_N_CASES)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--show", type=int, default=0, help="print case number N after generating")
    args = parser.parse_args()

    cases = generate_cases(args.n, args.seed)
    save_cases(cases)
    print(f"Saved {len(cases)} simulated cases to {CASES_DIR} (seed {args.seed})")
    for key, value in summarise(cases).items():
        print(f"  {key:<26} {value}")
    if args.show:
        case = cases[args.show - 1]
        print(f"\n--- {case.case_id} ---")
        for source in case.sources:
            print(f"\n[{source.source_id}] {source.type} ({source.timestamp})\n{source.text}")
        print("\n[hidden ground truth, never read by the pipeline]")
        print(case.ground_truth.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
