"""HTTP API for the web interface, and the server that hosts it.

Run:  uvicorn trustchain.api:app      (or: python -m trustchain.api)

The API adds no logic of its own. Every endpoint calls the same pipeline,
store and experiment functions as the command line, and returns what they
produce as JSON. If the web interface has been built (web/dist), it is served
from the same address, so the whole app is one process.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from trustchain import config, llm
from trustchain.evaluate import metric_rows, run_experiment, save_metrics
from trustchain.extractor import resolve_mode
from trustchain.feedback import claim_pushes
from trustchain.graph import graph_payload
from trustchain.pipeline import record_outcome, run_case
from trustchain.schemas import CaseFile, DecisionTrace
from trustchain.simulator import load_case_files, load_ground_truth
from trustchain.store import Store
from trustchain.trace import clear_trace_files

def _seed_state() -> None:
    """On a read-only host, start from the committed demo state so the app opens with every case decided."""
    target = config.STATE_DIR
    if target is None or config.DB_PATH.exists():
        return
    target.mkdir(parents=True, exist_ok=True)
    if config.DEMO_STATE_DIR.exists():
        shutil.copytree(config.DEMO_STATE_DIR, target, dirs_exist_ok=True)
    saved_metrics = config.RESULTS_DIR / "metrics.json"
    if saved_metrics.exists() and not config.METRICS_PATH.exists():
        shutil.copyfile(saved_metrics, config.METRICS_PATH)


_seed_state()

app = FastAPI(title="TrustChain AI", version=config.POLICY_VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json")

# One request at a time touches the database. Simple, and plenty for a demo.
_lock = threading.Lock()


class RunRequest(BaseModel):
    extractor: Literal["regex", "llm"] = "regex"


class OutcomeRequest(BaseModel):
    actual: Literal["simulated", "repaid", "defaulted"] = "simulated"
    extractor: Literal["regex", "llm"] = "regex"


@contextmanager
def _session() -> Iterator[tuple[dict[str, CaseFile], Store]]:
    """The case files (documents only, never the ground truth) and an open store."""
    with _lock:
        cases = {c.case_id: c for c in load_case_files(config.CASES_DIR)}
        store = Store(config.DB_PATH)
        try:
            yield cases, store
        finally:
            store.close()


def _known(case_id: str, cases: dict[str, CaseFile]) -> CaseFile:
    if case_id not in cases:
        raise HTTPException(status_code=404, detail=f"Unknown case: {case_id}")
    return cases[case_id]


def _detail(case: CaseFile, trace: DecisionTrace | None) -> dict:
    return {
        "case_id": case.case_id,
        "sources": [s.model_dump() for s in case.sources],
        "trace": trace.model_dump(mode="json") if trace else None,
        "graph": graph_payload(trace) if trace else None,
    }


def _experiment_summary() -> dict | None:
    """The saved before/after experiment, shaped for display."""
    if not config.METRICS_PATH.exists():
        return None
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    phase = metrics["feedback_phase"]
    return {
        "generated_at": metrics["generated_at"],
        "seed": metrics["seed"],
        "extractor": metrics["extractor"],
        "rows": [{"metric": m, "before": b, "after": a} for m, b, a in metric_rows(metrics)],
        "outcomes_recorded": phase["outcomes_recorded"],
        "decided": phase["decided"],
        "referred": phase["referred"],
        "held_out_cases": metrics["before"]["n_cases"],
        "causes": metrics["attribution"]["causes"],
        "held_out": [
            {
                "case_id": row["case_id"],
                "actual": row["actual"],
                "before_decision": row["before"]["decision"],
                "before_score": row["before"]["p_approve"],
                "before_confidence": row["before"]["confidence"],
                "after_decision": row["after"]["decision"],
                "after_score": row["after"]["p_approve"],
                "after_confidence": row["after"]["confidence"],
            }
            for row in metrics["held_out_detail"]
        ],
    }


def _error_case(trace: DecisionTrace) -> dict:
    """A wrong decision with its ranked misleading claims."""
    claims = {c.claim_id: c for c in trace.claims}
    return {
        "case_id": trace.case_id,
        "decision": trace.decision,
        "actual": trace.outcome.actual,
        "cause": trace.attribution.cause,
        "detail": trace.attribution.detail,
        "misleading": [
            {
                "rank": rank,
                "claim_id": m.claim_id,
                "field": m.field,
                "value": claims[m.claim_id].value,
                "source_id": m.source_id,
                "source_type": m.source_type,
                "push": m.push,
                "quote": claims[m.claim_id].quote,
            }
            for rank, m in enumerate(trace.attribution.misleading_claims, start=1)
        ],
        "pushes": claim_pushes(trace),
    }


# --- read ------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/overview")
def overview() -> dict:
    """Everything that is not specific to one case: the case list and the learned state."""
    with _session() as (cases, store):
        latest = {t.case_id: t for t in store.latest_traces()}
        params = store.beta_params()
        calibrator = store.calibrator()
        recorded = store.outcomes()
        return {
            "author": config.AUTHOR,
            "notice": config.DATA_NOTICE,
            "policy": {
                "approve_at": config.APPROVE_AT,
                "reject_at": config.REJECT_AT,
                "min_confidence": config.MIN_CONFIDENCE,
                "conflict_gap_pct": config.CONFLICT_GAP_PCT,
                "max_weight": max(config.WEIGHTS.values()),
            },
            "source_types": list(config.SOURCE_TYPES),
            "prior_reliability": config.PRIOR_ALPHA / (config.PRIOR_ALPHA + config.PRIOR_BETA),
            "llm": {"configured": llm.llm_configured(), "model": llm.model_name()},
            "default_extractor": resolve_mode(None),
            "cases": [
                {
                    "case_id": case_id,
                    "documents": [s.type for s in case.sources],
                    "decision": latest[case_id].decision if case_id in latest else None,
                    "outcome": latest[case_id].outcome.actual if case_id in latest and latest[case_id].outcome else None,
                    "was_correct": latest[case_id].outcome.was_correct if case_id in latest and latest[case_id].outcome else None,
                    # False for held-out cases: their outcome is shown, but it never fed the learning.
                    "outcome_recorded": case_id in recorded,
                }
                for case_id, case in cases.items()
            ],
            "reliability": [
                {
                    "source_type": t,
                    "alpha": params[t][0],
                    "beta": params[t][1],
                    "reliability": round(params[t][0] / sum(params[t]), 4),
                }
                for t in config.SOURCE_TYPES
            ],
            "history": [
                {"step": h["step"], "case_id": h["case_id"], "source_type": h["source_type"], "reliability": h["reliability"]}
                for h in store.reliability_history()
            ],
            "calibration": calibrator.describe() if calibrator else None,
            "experiment": _experiment_summary(),
            "errors": [_error_case(t) for t in latest.values() if t.attribution],
        }


@app.get("/api/cases/{case_id}")
def case_detail(case_id: str) -> dict:
    """One case: its documents, its latest decision trace and its evidence graph."""
    with _session() as (cases, store):
        case = _known(case_id, cases)
        return _detail(case, store.latest_trace(case_id))


@app.get("/api/cases/{case_id}/trace.json")
def download_trace(case_id: str) -> Response:
    """The machine-readable decision trace, as a file download."""
    with _session() as (cases, store):
        _known(case_id, cases)
        trace = store.latest_trace(case_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"{case_id} has not been run yet.")
    return Response(
        content=trace.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{trace.trace_id}.json"'},
    )


# --- write -----------------------------------------------------------------
@app.post("/api/cases/{case_id}/run")
def run(case_id: str, body: RunRequest) -> dict:
    with _session() as (cases, store):
        trace = run_case(_known(case_id, cases), store, body.extractor)
        return {"message": f"{case_id}: {trace.decision}."}


@app.post("/api/cases/{case_id}/outcome")
def outcome(case_id: str, body: OutcomeRequest) -> dict:
    """The feedback step. 'simulated' records the outcome the simulator drew for this case."""
    with _session() as (cases, store):
        _known(case_id, cases)
        if store.latest_trace(case_id) is None:
            raise HTTPException(status_code=409, detail="Run the case first, then record its outcome.")
        if case_id in store.outcomes():
            raise HTTPException(status_code=409, detail=f"The outcome of {case_id} is already recorded. Each outcome counts once.")
        actual = load_ground_truth(case_id, config.CASES_DIR).outcome if body.actual == "simulated" else body.actual
        record_outcome(case_id, actual, store, list(cases.values()), body.extractor)
        return {"message": f"{case_id}: outcome '{actual}' recorded. Reliability and calibration updated."}


@app.post("/api/experiment")
def experiment(body: RunRequest) -> dict:
    """Reset the learned state, then run the before/after experiment on all cases."""
    with _lock:
        if not load_case_files(config.CASES_DIR):
            raise HTTPException(status_code=409, detail="No cases found. Generate them with the simulator first.")
        metrics = run_experiment(extractor_mode=body.extractor, db_path=config.DB_PATH, cases_dir=config.CASES_DIR)
        save_metrics(metrics, config.METRICS_PATH)
    return {"message": "Experiment finished. See the Feedback tab."}


@app.post("/api/reset")
def reset() -> dict:
    with _session() as (_cases, store):
        store.reset()
        clear_trace_files()
        return {"message": "Learned state reset to the priors."}


# --- the web interface -----------------------------------------------------
if config.WEB_DIST.exists():
    app.mount("/", StaticFiles(directory=config.WEB_DIST, html=True), name="web")
else:

    @app.get("/")
    def not_built() -> dict:
        return {"message": "The web interface is not built yet. Run: cd web && npm install && npm run build"}


def main() -> None:
    import uvicorn

    uvicorn.run("trustchain.api:app", host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))


if __name__ == "__main__":
    main()
