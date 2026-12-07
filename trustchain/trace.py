"""Builds and saves the DecisionTrace: the machine-readable audit trail.

The trace id is a hash of the trace's contents, so the same documents under the
same learned state always produce the same id. Also writes the plain-language
explanation (LLM if available, otherwise a template), from the trace only.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from trustchain import llm
from trustchain.config import APPROVE_AT, CACHE_DIR, MIN_CONFIDENCE, POLICY_VERSION, REJECT_AT, TRACES_DIR
from trustchain.schemas import (
    Claim,
    Conflict,
    DecisionLabel,
    DecisionTrace,
    ExplanationResult,
    FactorContribution,
    PolicyRecord,
    SourceRef,
)
from trustchain.store import now_iso


def build_trace(
    *,
    case_id: str,
    extractor: str,
    sources: list[SourceRef],
    claims: list[Claim],
    conflicts: list[Conflict],
    missing: list[str],
    missing_documents: list[str],
    factors: list[FactorContribution],
    score: float,
    p_approve: float,
    raw_confidence: float,
    calibrated_confidence: float,
    calibration: str,
    policy: PolicyRecord,
    decision: DecisionLabel,
) -> DecisionTrace:
    body = {
        "case_id": case_id,
        "policy_version": POLICY_VERSION,
        "extractor": extractor,
        "sources": [s.model_dump() for s in sources],
        "claims": [c.model_dump() for c in claims],
        "unverified_claim_ids": [c.claim_id for c in claims if not c.quote_verified],
        "conflicts": [c.model_dump() for c in conflicts],
        "missing": missing,
        "missing_documents": missing_documents,
        "factors": [f.model_dump() for f in factors],
        "score": score,
        "p_approve": p_approve,
        "raw_confidence": raw_confidence,
        "calibrated_confidence": calibrated_confidence,
        "calibration": calibration,
        "policy": policy.model_dump(),
        "decision": decision,
    }
    digest = hashlib.sha1(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:8]
    trace_id = f"tr_{case_id.split('_')[-1]}_{digest}"
    return DecisionTrace(trace_id=trace_id, created_at=now_iso(), **body)


def save_trace_json(trace: DecisionTrace, directory: Path | None = None) -> Path:
    directory = directory or TRACES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{trace.trace_id}.json"
    path.write_text(trace.model_dump_json(indent=2), encoding="utf-8")
    return path


def clear_trace_files(directory: Path | None = None) -> None:
    """Delete saved trace files (used when the learned state is reset)."""
    for path in (directory or TRACES_DIR).glob("tr_*.json"):
        path.unlink()


# --- explanation -----------------------------------------------------------
def _cite(claim_ids: list[str]) -> str:
    return f" ({', '.join(claim_ids)})" if claim_ids else ""


def template_explanation(trace: DecisionTrace) -> str:
    """Three or four plain sentences built from the trace, citing claim ids."""
    p, conf = trace.p_approve, trace.calibrated_confidence
    if trace.decision == "approve":
        first = f"Approved: the approval score is {p:.2f} and confidence is {conf:.2f}."
    elif trace.decision == "reject":
        first = f"Rejected: the approval score is only {p:.2f} and confidence is {conf:.2f}."
    elif REJECT_AT < p < APPROVE_AT:
        first = f"Referred to a human: the approval score {p:.2f} is between the reject and approve cut-offs."
    else:
        first = (
            f"Referred to a human: the approval score is {p:.2f}, but confidence {conf:.2f} "
            f"is below the {MIN_CONFIDENCE:.2f} needed to decide automatically."
        )

    ranked = sorted(trace.factors, key=lambda f: f.contribution)
    weakest, strongest = ranked[0], ranked[-1]
    parts = []
    if strongest.contribution > 0:
        parts.append(f"{strongest.name} helped most ({strongest.contribution:+.2f}){_cite(strongest.based_on)}")
    if weakest.contribution < 0:
        parts.append(f"{weakest.name} counted most against ({weakest.contribution:+.2f}){_cite(weakest.based_on)}")
    second = ("Among the factors, " + " and ".join(parts) + ".") if parts else "No factor moved the score."

    if trace.conflicts:
        notes = [
            f"{c.field} differs by {c.gap_pct:.0f}% across {', '.join(c.claim_ids)}, and {c.trusted_claim_id} was trusted"
            for c in trace.conflicts
        ]
        third = "Sources conflict: " + "; ".join(notes) + "."
    else:
        third = "No sources conflict."

    gaps = []
    if trace.missing:
        gaps.append(f"missing information: {', '.join(trace.missing)}")
    if trace.unverified_claim_ids:
        gaps.append(f"claims ignored because their quote was not found: {', '.join(trace.unverified_claim_ids)}")
    fourth = ("; ".join(gaps).capitalize() + ".") if gaps else "No required information is missing."
    return " ".join([first, second, third, fourth])


EXPLAIN_SYSTEM = (
    "You explain a loan decision to a loan officer in 3 to 4 plain sentences. Use only the JSON decision "
    "trace you are given. Cite the claim ids you rely on in brackets, like (c3). State the decision, the main "
    "factors, any conflicts between sources and any missing information. Do not add facts, numbers or advice "
    "that are not in the trace."
)


def _llm_explanation(trace: DecisionTrace, cache_dir: Path) -> str:
    path = cache_dir / f"explain_{trace.trace_id}.json"
    if path.exists():
        return ExplanationResult.model_validate_json(path.read_text(encoding="utf-8")).explanation
    payload = trace.model_dump(exclude={"explanation", "explanation_by", "outcome", "attribution", "created_at"})
    result = llm.complete_json(EXPLAIN_SYSTEM, json.dumps(payload), ExplanationResult)
    known = {c.claim_id for c in trace.claims}
    cited = set(re.findall(r"\bc\d+\b", result.explanation))
    if not result.explanation.strip() or not cited or not cited <= known:
        raise llm.LLMError("explanation cites no claim, or a claim that is not in the trace")
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result.explanation.strip()


def explain(trace: DecisionTrace, mode: str, cache_dir: Path | None = None) -> tuple[str, str]:
    """Return (explanation, who wrote it). Falls back to the template on any LLM problem."""
    if mode == "llm" and trace.claims:
        try:
            return _llm_explanation(trace, cache_dir or CACHE_DIR), "llm"
        except llm.LLMError:
            pass
    return template_explanation(trace), "template"
