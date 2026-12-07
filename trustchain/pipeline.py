"""The pipeline: documents in, DecisionTrace out. Also the 'record outcome' step.

run_case never sees the simulator's ground truth: it takes a CaseFile, which
only holds the documents. Everything after extraction is deterministic.
"""
from __future__ import annotations

from trustchain.attribution import attribute
from trustchain.confidence import Calibrator, calibrate, fit_calibrator, raw_confidence
from trustchain.config import REQUIRED_FIELDS
from trustchain.conflicts import (
    find_conflicts,
    find_missing,
    missing_documents,
    resolve_fields,
    source_weights,
    stale_source_ids,
)
from trustchain.extractor import extract_claims, resolve_mode
from trustchain.feedback import apply_outcome, lean_was_correct, make_outcome
from trustchain.schemas import CaseFile, DecisionTrace, SourceRef
from trustchain.scoring import build_factors, decide, policy_record, score_factors
from trustchain.store import Store
from trustchain.trace import build_trace, explain, save_trace_json


def score_case(case: CaseFile, store: Store, extractor_mode: str | None = None) -> DecisionTrace:
    """Steps 1-6: extract, find conflicts and gaps, score, set confidence, decide."""
    mode = resolve_mode(extractor_mode)
    reliability = store.reliability()

    # 1. Extraction: claims per source, each with a verified quote.
    claims, extracted_by = extract_claims(case.sources, mode)

    # 2-3. Conflicts between sources, and required fields nobody covers.
    conflicts = find_conflicts(claims, case.sources, reliability)
    missing = find_missing(claims)

    # 4. Scoring: one value per field, then four weighted factors.
    weights = source_weights(case.sources, reliability)
    resolved = resolve_fields(claims, conflicts, weights)
    factors = build_factors(resolved)
    score, p_approve = score_factors(factors)

    # 5. Confidence: decision margin x evidence quality, then calibration.
    coverage = 1 - len(missing) / len(REQUIRED_FIELDS)
    mean_reliability = sum(weights.values()) / len(weights) if weights else 0.0
    raw = raw_confidence(p_approve, coverage, mean_reliability, len(conflicts))
    calibrated, calibration = calibrate(raw, store.calibrator())

    # 6. Decision.
    decision = decide(p_approve, calibrated)

    stale = stale_source_ids(case.sources)
    return build_trace(
        case_id=case.case_id,
        extractor=mode,
        sources=[
            SourceRef(
                source_id=s.source_id,
                type=s.type,
                timestamp=s.timestamp,
                reliability=reliability[s.type],
                stale=s.source_id in stale,
                extracted_by=extracted_by[s.source_id],
            )
            for s in sorted(case.sources, key=lambda s: s.source_id)
        ],
        claims=claims,
        conflicts=conflicts,
        missing=missing,
        missing_documents=missing_documents(case.sources),
        factors=factors,
        score=score,
        p_approve=p_approve,
        raw_confidence=raw,
        calibrated_confidence=calibrated,
        calibration=calibration,
        policy=policy_record(p_approve, calibrated),
        decision=decision,
    )


def run_case(case: CaseFile, store: Store, extractor_mode: str | None = None, save: bool = True) -> DecisionTrace:
    """Score a case, write its explanation (step 7) and save the trace."""
    trace = score_case(case, store, extractor_mode)
    trace.explanation, trace.explanation_by = explain(trace, trace.extractor)

    # If this case's outcome was recorded earlier, show it on the new trace too.
    # This happens after the decision, so it cannot influence it.
    known = store.outcomes().get(case.case_id)
    if known:
        previous = store.latest_trace(case.case_id)
        trace.outcome = make_outcome(trace, known)
        if previous and previous.outcome:  # keep the record of what that outcome taught the system
            trace.outcome.reliability_updates = previous.outcome.reliability_updates
        trace.attribution = attribute(trace, store.reliability())

    if save:
        store.register_case(case)
        store.save_trace(trace)
        save_trace_json(trace)
    return trace


def recalibrate(store: Store, cases: list[CaseFile], extractor_mode: str | None = None) -> Calibrator | None:
    """Refit Platt scaling on every case whose outcome is known.

    Past cases are re-scored with today's source reliabilities first, so the
    calibrator learns on the same confidence scale that new cases will get.
    """
    by_id = {c.case_id: c for c in cases}
    pairs: list[tuple[float, bool]] = []
    for case_id, actual in store.outcomes().items():
        if case_id in by_id:
            rescored = score_case(by_id[case_id], store, extractor_mode)
            pairs.append((rescored.raw_confidence, lean_was_correct(rescored, actual)))
    calibrator = fit_calibrator(pairs)
    store.save_calibrator(calibrator)
    return calibrator


def record_outcome(
    case_id: str, actual: str, store: Store, cases: list[CaseFile], extractor_mode: str | None = None
) -> DecisionTrace:
    """The feedback step: attach the real outcome, update trust, explain any error."""
    trace = store.latest_trace(case_id)
    if trace is None:
        raise ValueError(f"Run {case_id} before recording its outcome.")
    if case_id in store.outcomes():
        return trace  # each outcome is counted once
    trace = apply_outcome(trace, actual, store)
    trace.attribution = attribute(trace, store.reliability())
    store.save_outcome(case_id, actual, trace.trace_id)
    store.save_trace(trace)
    save_trace_json(trace)
    recalibrate(store, cases, extractor_mode)
    return trace


if __name__ == "__main__":  # python -m trustchain.pipeline [case_id]
    import sys

    from trustchain.simulator import load_case_files

    files = {c.case_id: c for c in load_case_files()}
    wanted = sys.argv[1] if len(sys.argv) > 1 else sorted(files)[0]
    print(run_case(files[wanted], Store()).model_dump_json(indent=2))
