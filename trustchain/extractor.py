"""Document -> claims. Two extractors (regex, llm) and the quote check.

Every claim carries the exact text it was read from. A claim whose quote is
not found in its source is kept in the trace but never used for a decision.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from trustchain import llm
from trustchain.config import CACHE_DIR, REQUIRED_FIELDS
from trustchain.schemas import Claim, ExtractedClaim, ExtractionResult, Source

NUM = r"(?P<num>\d[\d,]*(?:\.\d+)?)"
GAP = r"[^\d\n]{0,40}?"  # words between the label and the number, same line only

# Keyword-anchored patterns. The first pattern that matches a field wins.
PATTERNS: dict[str, list[str]] = {
    "monthly_income": [
        rf"(?:monthly income|take-home income|salary credit(?:ed)?|monthly salary|take-home pay|CREDITS[ \t]+Salary){GAP}{NUM}",
    ],
    "monthly_debt_payments": [
        rf"(?:EMI obligations|obligations amount to|MONTHLY DEBT|EMI debits|loan repayments debited|EMI / loans){GAP}{NUM}",
    ],
    "credit_score": [
        r"(?:credit score|bureau score|SCORE)[^\d\n]{0,30}?(?P<num>\d{3})\b",
    ],
    "employment_months": [
        r"(?:time with current employer|working at [^\n]{0,40}? for|tenure \(months\)|length of service|been with us for|service period)"
        r"[ \t]*:?[ \t]*(?P<dur>\d+[ \t]*years?(?:[ \t]*(?:and[ \t]+)?\d+[ \t]*months?)?|\d+[ \t]*months?|\d+)",
    ],
    "loan_amount": [
        rf"(?:loan amount|loan of|loan sought)[^\d\n]{{0,20}}?{NUM}(?:[ \t]*(?P<unit>lakh))?",
    ],
    "existing_defaults": [
        r"(?:defaults declared|past defaults[^\d\n:]{0,20}|accounts in default|DEFAULTS)[ \t]*[:.]*[ \t]*(?P<num>\d+|none|nil)\b",
        r"records show[ \t]+(?P<num>\d+)[ \t]+defaulted",
    ],
}


# --- number parsing --------------------------------------------------------
def parse_number(text: str) -> float | None:
    """'Rs 1,20,000' -> 120000.0, '4.5 lakh' -> 450000.0, 'None' -> 0.0."""
    lowered = text.strip().lower()
    if lowered in {"none", "nil", "no"}:
        return 0.0
    match = re.search(r"\d[\d,]*(?:\.\d+)?", lowered)
    if not match:
        return None
    number = float(match.group(0).replace(",", ""))
    if "lakh" in lowered:
        number *= 100_000
    return round(number, 2)


def parse_duration_months(text: str) -> float | None:
    """'3 years and 4 months' -> 40.0, '40 months' -> 40.0, '40' -> 40.0."""
    years = re.search(r"(\d+)[ \t]*years?", text, re.IGNORECASE)
    months = re.search(r"(\d+)[ \t]*months?", text, re.IGNORECASE)
    if years or months:
        return float((int(years.group(1)) * 12 if years else 0) + (int(months.group(1)) if months else 0))
    bare = re.search(r"\d+", text)
    return float(bare.group(0)) if bare else None


# --- regex extractor (no API key needed) -----------------------------------
def regex_extract(source: Source) -> list[ExtractedClaim]:
    found: list[ExtractedClaim] = []
    for field, patterns in PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, source.text, re.IGNORECASE)
            if not match:
                continue
            groups = match.groupdict()
            if groups.get("dur"):
                value = parse_duration_months(groups["dur"])
            else:
                value = parse_number(groups["num"] + (" lakh" if groups.get("unit") else ""))
            if value is not None:
                found.append(ExtractedClaim(field=field, value=value, quote=match.group(0)))
                break
    return found


# --- LLM extractor (cached) ------------------------------------------------
EXTRACT_SYSTEM = (
    "You read one document from a loan application file and list the facts it states. "
    "Allowed fields: monthly_income (INR per month), monthly_debt_payments (INR per month, EMIs or loan repayments), "
    "credit_score, employment_months (convert years to months), loan_amount (INR; 1 lakh = 100000), "
    "existing_defaults (count; 'None' means 0). "
    "For each fact return field, value as a plain number, and quote: the shortest piece of the document, "
    "copied character for character, that states the fact. Only report what is written. Never guess. "
    "Skip fields the document does not mention."
)


def _cache_path(source: Source, cache_dir: Path) -> Path:
    digest = hashlib.sha1(f"{llm.model_name()}|{source.text}".encode("utf-8")).hexdigest()[:12]
    return cache_dir / f"extract_{source.case_id}_{source.source_id}_{digest}.json"


def llm_extract(source: Source, cache_dir: Path | None = None) -> tuple[list[ExtractedClaim], str]:
    """Return (claims, how they were obtained). Reads the cache before calling the API."""
    cache_dir = cache_dir or CACHE_DIR
    path = _cache_path(source, cache_dir)
    if path.exists():
        cached = ExtractionResult.model_validate_json(path.read_text(encoding="utf-8"))
        return cached.claims, "llm (cached)"
    result = llm.complete_json(EXTRACT_SYSTEM, f"Document type: {source.type}\n\n{source.text}", ExtractionResult)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result.claims, "llm"


# --- shared ----------------------------------------------------------------
def resolve_mode(mode: str | None) -> str:
    """'llm' or 'regex'. Defaults to the EXTRACTOR env var, then to regex."""
    chosen = (mode or os.getenv("EXTRACTOR") or "regex").strip().lower()
    return "llm" if chosen == "llm" else "regex"


def _extract_one(source: Source, mode: str) -> tuple[list[ExtractedClaim], str]:
    if mode == "llm":
        try:
            return llm_extract(source)
        except llm.LLMError:
            return regex_extract(source), "regex (LLM fallback)"
    return regex_extract(source), "regex"


def _numeric(value: float | str) -> float | str:
    """LLMs sometimes return '85,000' as text. Turn it into a number if possible."""
    if isinstance(value, str):
        parsed = parse_number(value)
        return parsed if parsed is not None else value
    return float(value)


def extract_claims(sources: list[Source], mode: str | None = None) -> tuple[list[Claim], dict[str, str]]:
    """Extract claims from every source and verify every quote.

    Returns the claims (ids c1, c2, ... in source order) and, per source_id,
    which extractor produced them.
    """
    mode = resolve_mode(mode)
    claims: list[Claim] = []
    extracted_by: dict[str, str] = {}
    for source in sorted(sources, key=lambda s: s.source_id):
        raw, how = _extract_one(source, mode)
        extracted_by[source.source_id] = how
        seen: set[str] = set()
        for item in raw:
            if item.field not in REQUIRED_FIELDS or item.field in seen:
                continue  # unknown field, or a second claim for the same field
            seen.add(item.field)
            claims.append(
                Claim(
                    claim_id=f"c{len(claims) + 1}",
                    field=item.field,
                    value=_numeric(item.value),
                    source_id=source.source_id,
                    quote=item.quote,
                    quote_verified=bool(item.quote) and item.quote in source.text,
                )
            )
    return claims, extracted_by


def clear_cache(cache_dir: Path | None = None) -> int:
    """Delete cached LLM answers. Returns how many files were removed."""
    removed = 0
    for path in (cache_dir or CACHE_DIR).glob("*.json"):
        path.unlink()
        removed += 1
    return removed


if __name__ == "__main__":  # quick look: python -m trustchain.extractor
    from trustchain.simulator import load_case_files

    case = load_case_files()[0]
    found, _ = extract_claims(case.sources)
    print(json.dumps([c.model_dump() for c in found], indent=2))
