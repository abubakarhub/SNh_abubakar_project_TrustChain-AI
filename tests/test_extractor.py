from __future__ import annotations

import json

import pytest

from tests.helpers import source
from trustchain import llm
from trustchain.conflicts import find_missing
from trustchain.extractor import extract_claims, parse_duration_months, parse_number
from trustchain.simulator import generate_cases


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Rs 1,20,000", 120_000), ("INR 85,000", 85_000), ("4.5 lakh", 450_000), ("12.3 lakh", 1_230_000), ("None", 0), ("712", 712)],
)
def test_parse_number(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3 years and 4 months", 40), ("3 years 4 months", 40), ("1 year", 12), ("8 months", 8), ("40", 40)],
)
def test_parse_duration(text, expected):
    assert parse_duration_months(text) == expected


@pytest.mark.parametrize("seed", [7, 1, 2])
def test_regex_reads_back_every_value_the_simulator_wrote(seed):
    """Measured, not assumed: every stated value in every document is extracted."""
    for case in generate_cases(40, seed):
        claims, _ = extract_claims(case.sources, "regex")
        got = {(c.source_id, c.field): c.value for c in claims}
        want = {(sid, field): value for sid, fields in case.ground_truth.stated.items() for field, value in fields.items()}
        assert got == want, case.case_id
        assert all(c.quote_verified for c in claims)


def test_claim_ids_are_sequential_and_quotes_come_from_the_text():
    case = generate_cases(1, 7)[0]
    claims, extracted_by = extract_claims(case.sources, "regex")
    assert [c.claim_id for c in claims] == [f"c{i}" for i in range(1, len(claims) + 1)]
    texts = {s.source_id: s.text for s in case.sources}
    assert all(c.quote in texts[c.source_id] for c in claims)
    assert set(extracted_by.values()) == {"regex"}


# --- LLM path, with the network call replaced by a fake --------------------
DOC = source("s4", text="Net monthly salary: Rs 85,000\nLength of service: 40 months")
GOOD = json.dumps(
    {
        "claims": [
            {"field": "monthly_income", "value": 85000, "quote": "Net monthly salary: Rs 85,000"},
            {"field": "employment_months", "value": 40, "quote": "Length of service: 40 months"},
        ]
    }
)


def fake_llm(monkeypatch, replies: list[str]) -> list[int]:
    calls: list[int] = []

    def chat(messages):
        calls.append(len(messages))
        return replies[len(calls) - 1]

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(llm, "_chat", chat)
    return calls


def test_llm_extraction_is_validated_and_cached(monkeypatch):
    calls = fake_llm(monkeypatch, [GOOD])
    claims, how = extract_claims([DOC], "llm")
    assert how == {"s4": "llm"}
    assert [(c.field, c.value, c.quote_verified) for c in claims] == [
        ("monthly_income", 85000, True),
        ("employment_months", 40, True),
    ]
    again, how = extract_claims([DOC], "llm")  # no second reply available: must come from the cache
    assert how == {"s4": "llm (cached)"}
    assert again == claims
    assert len(calls) == 1


def test_llm_gets_one_retry_on_invalid_json(monkeypatch):
    calls = fake_llm(monkeypatch, ["Sure! Here you go.", f"```json\n{GOOD}\n```"])
    claims, how = extract_claims([DOC], "llm")
    assert how == {"s4": "llm"}
    assert len(claims) == 2
    assert len(calls) == 2


def test_llm_falls_back_to_regex_after_two_invalid_answers(monkeypatch):
    calls = fake_llm(monkeypatch, ["not json", '{"wrong": true}'])
    claims, how = extract_claims([DOC], "llm")
    assert how == {"s4": "regex (LLM fallback)"}
    assert {c.field: c.value for c in claims} == {"monthly_income": 85000, "employment_months": 40}
    assert len(calls) == 2


def test_llm_mode_without_a_key_uses_regex():
    claims, how = extract_claims([DOC], "llm")
    assert how == {"s4": "regex (LLM fallback)"}
    assert len(claims) == 2


def test_invented_quote_is_kept_but_not_verified(monkeypatch):
    invented = json.dumps({"claims": [{"field": "monthly_income", "value": 990000, "quote": "Salary: Rs 9,90,000"}]})
    fake_llm(monkeypatch, [invented])
    claims, _ = extract_claims([DOC], "llm")
    assert len(claims) == 1
    assert claims[0].quote_verified is False
    assert "monthly_income" in find_missing(claims)  # an unverified claim covers nothing


def test_unknown_fields_and_text_numbers_from_the_llm(monkeypatch):
    reply = json.dumps(
        {
            "claims": [
                {"field": "favourite_colour", "value": "blue", "quote": "Net"},
                {"field": "monthly_income", "value": "85,000", "quote": "Net monthly salary: Rs 85,000"},
            ]
        }
    )
    fake_llm(monkeypatch, [reply])
    claims, _ = extract_claims([DOC], "llm")
    assert [(c.field, c.value) for c in claims] == [("monthly_income", 85000)]
