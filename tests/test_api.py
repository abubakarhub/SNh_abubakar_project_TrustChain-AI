"""The HTTP API, driven the way the web interface drives it."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from trustchain import api
from trustchain.simulator import generate_cases, save_cases

CASES = generate_cases(40, 7)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API pointed at a temporary copy of the data, so the real state is untouched."""
    save_cases(CASES, tmp_path / "cases")
    monkeypatch.setattr("trustchain.config.CASES_DIR", tmp_path / "cases")
    monkeypatch.setattr("trustchain.config.DB_PATH", tmp_path / "api.db")
    monkeypatch.setattr("trustchain.config.METRICS_PATH", tmp_path / "metrics.json")
    return TestClient(api.app)


def summary(client: TestClient, case_id: str) -> dict:
    return next(c for c in client.get("/api/overview").json()["cases"] if c["case_id"] == case_id)


def test_overview_before_anything_has_run(client):
    body = client.get("/api/overview").json()
    assert body["author"] == "Abubakar Siddiqui"
    assert body["notice"] == "All applicant data is simulated."
    assert len(body["cases"]) == 40
    assert all(c["decision"] is None for c in body["cases"])
    assert [r["reliability"] for r in body["reliability"]] == [0.8, 0.8, 0.8, 0.8]
    assert body["history"] == [] and body["errors"] == []
    assert body["experiment"] is None and body["calibration"] is None
    assert body["policy"] == {"approve_at": 0.65, "reject_at": 0.35, "min_confidence": 0.6, "conflict_gap_pct": 15.0, "max_weight": 3.0}


def test_the_api_never_returns_the_ground_truth(client):
    """The hidden outcome and true profile must not leak through any read endpoint."""
    client.post("/api/cases/case_0001/run", json={"extractor": "regex"})
    for path in ("/api/overview", "/api/cases/case_0001", "/api/cases/case_0001/trace.json"):
        text = client.get(path).text
        assert "ground_truth" not in text and "p_default" not in text and "planted" not in text, path


def test_run_a_case_then_read_its_trace_graph_and_download(client):
    before = client.get("/api/cases/case_0001").json()
    assert before["trace"] is None and before["graph"] is None
    assert [s["type"] for s in before["sources"]] == ["credit_report", "bank_statement", "employer_letter"]
    assert client.get("/api/cases/case_0001/trace.json").status_code == 404

    reply = client.post("/api/cases/case_0001/run", json={"extractor": "regex"})
    assert reply.status_code == 200 and reply.json()["message"].startswith("case_0001: ")

    detail = client.get("/api/cases/case_0001").json()
    trace = detail["trace"]
    assert trace["decision"] in {"approve", "reject", "refer"}
    assert summary(client, "case_0001")["decision"] == trace["decision"]
    assert len(trace["policy"]["checks"]) == 3
    assert {n["kind"] for n in detail["graph"]["nodes"]} == {"source", "claim", "factor", "decision"}

    download = client.get("/api/cases/case_0001/trace.json")
    assert download.headers["content-disposition"] == f'attachment; filename="{trace["trace_id"]}.json"'
    assert json.loads(download.text) == trace  # the download is the same trace, byte for byte in meaning


def test_recording_an_outcome_needs_a_run_and_counts_once(client):
    assert client.post("/api/cases/case_0002/outcome", json={}).status_code == 409  # not run yet
    client.post("/api/cases/case_0002/run", json={})
    first = client.post("/api/cases/case_0002/outcome", json={"actual": "simulated"})
    assert first.status_code == 200
    assert CASES[1].ground_truth.outcome in first.json()["message"]  # 'simulated' means the simulator's outcome
    again = client.post("/api/cases/case_0002/outcome", json={"actual": "defaulted"})
    assert again.status_code == 409 and "already recorded" in again.json()["detail"]

    body = client.get("/api/overview").json()
    assert summary(client, "case_0002")["outcome"] == CASES[1].ground_truth.outcome
    assert summary(client, "case_0002")["outcome_recorded"] is True
    assert len(body["history"]) == 4 and {h["step"] for h in body["history"]} == {1}


def test_bad_input_is_rejected(client):
    assert client.get("/api/cases/case_9999").status_code == 404
    assert client.post("/api/cases/case_9999/run", json={}).status_code == 404
    assert client.post("/api/cases/..%2F..%2Fsecrets/outcome", json={}).status_code in (404, 405)  # no path tricks
    assert client.post("/api/cases/case_0001/run", json={"extractor": "magic"}).status_code == 422
    assert client.post("/api/cases/case_0001/outcome", json={"actual": "maybe"}).status_code == 422


def test_experiment_then_reset(client, tmp_path):
    reply = client.post("/api/experiment", json={"extractor": "regex"})
    assert reply.status_code == 200
    assert (tmp_path / "metrics.json").exists()

    body = client.get("/api/overview").json()
    experiment = body["experiment"]
    assert experiment["outcomes_recorded"] == 25 and experiment["held_out_cases"] == 15
    assert len(experiment["held_out"]) == 15
    assert experiment["rows"][0] == {"metric": "Held-out cases", "before": "15", "after": "15"}
    assert len(body["history"]) == 25 * 4
    assert body["calibration"].startswith("platt(")
    assert sum(c["decision"] is not None for c in body["cases"]) == 40
    assert len(body["errors"]) == sum(c["was_correct"] is False for c in body["cases"])
    # Every case shows its outcome, but only the 25 feedback cases fed the learning.
    assert sum(c["outcome"] is not None for c in body["cases"]) == 40
    assert sum(c["outcome_recorded"] for c in body["cases"]) == 25
    for error in body["errors"]:
        assert [m["rank"] for m in error["misleading"]] == list(range(1, len(error["misleading"]) + 1))
        assert all(m["claim_id"] in error["pushes"] for m in error["misleading"])

    assert client.post("/api/reset").status_code == 200
    body = client.get("/api/overview").json()
    assert all(c["decision"] is None for c in body["cases"])
    assert body["history"] == [] and body["errors"] == [] and body["calibration"] is None
    assert [r["reliability"] for r in body["reliability"]] == [0.8, 0.8, 0.8, 0.8]


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}
