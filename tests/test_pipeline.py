from __future__ import annotations

import json

import pytest

from trustchain.config import REQUIRED_FIELDS
from trustchain.evaluate import format_markdown, format_table, run_experiment, split_cases
from trustchain.graph import build_graph, graph_payload
from trustchain.pipeline import record_outcome, run_case
from trustchain.schemas import CaseFile
from trustchain.scoring import logistic
from trustchain.simulator import generate_cases, load_case_files, save_cases

CASES = generate_cases(40, 7)
FILES = [CaseFile(case_id=c.case_id, sources=c.sources) for c in CASES]


def test_simulator_is_deterministic():
    assert generate_cases(40, 7) == CASES
    assert generate_cases(40, 8) != CASES


def test_the_pipeline_input_has_no_ground_truth(tmp_path):
    save_cases(CASES[:3], tmp_path)
    assert "ground_truth" in json.loads((tmp_path / "case_0001.json").read_text(encoding="utf-8"))
    loaded = load_case_files(tmp_path)
    assert len(loaded) == 3
    assert all(not hasattr(case, "ground_truth") for case in loaded)
    assert all("ground_truth" not in case.model_dump() for case in loaded)


def test_every_case_produces_a_complete_consistent_trace(store):
    for case in FILES:
        trace = run_case(case, store, "regex", save=False)
        assert trace.decision in {"approve", "reject", "refer"}
        assert trace.score == pytest.approx(sum(f.contribution for f in trace.factors), abs=1e-4)
        assert trace.p_approve == pytest.approx(logistic(trace.score), abs=1e-4)
        assert 0 <= trace.raw_confidence <= 1
        claim_ids = {c.claim_id for c in trace.claims}
        assert all(set(f.based_on) <= claim_ids for f in trace.factors)
        assert all(set(c.claim_ids) <= claim_ids for c in trace.conflicts)
        assert set(trace.missing) <= set(REQUIRED_FIELDS)
        assert trace.explanation and trace.explanation_by == "template"
        assert trace.policy.applied.split(":")[0] == trace.decision
        assert len(trace.policy.checks) == 3


def test_same_input_and_state_give_the_same_trace(store):
    first = run_case(FILES[0], store, "regex", save=False)
    second = run_case(FILES[0], store, "regex", save=False)
    assert first.trace_id == second.trace_id
    assert first.model_dump(exclude={"created_at"}) == second.model_dump(exclude={"created_at"})


def test_llm_mode_without_a_key_still_runs(store):
    trace = run_case(FILES[0], store, "llm", save=False)
    assert trace.explanation_by == "template"
    assert {s.extracted_by for s in trace.sources} == {"regex (LLM fallback)"}


def test_recording_an_outcome_needs_a_trace_and_counts_once(store):
    case = FILES[0]
    with pytest.raises(ValueError):
        record_outcome(case.case_id, "repaid", store, FILES, "regex")
    run_case(case, store, "regex")
    record_outcome(case.case_id, "repaid", store, FILES, "regex")
    params = store.beta_params()
    record_outcome(case.case_id, "defaulted", store, FILES, "regex")  # ignored: already recorded
    assert store.beta_params() == params
    assert store.outcomes() == {case.case_id: "repaid"}
    assert store.latest_trace(case.case_id).outcome.actual == "repaid"
    assert store.calibrator() is None  # one outcome is far fewer than ten


def test_a_later_run_of_the_same_case_shows_the_known_outcome(store):
    case = FILES[0]
    run_case(case, store, "regex")
    record_outcome(case.case_id, "repaid", store, FILES, "regex")
    assert run_case(case, store, "regex").outcome.actual == "repaid"


def test_evidence_graph_has_the_four_node_kinds_and_three_edge_kinds(store):
    conflicted = next(t for t in (run_case(c, store, "regex", save=False) for c in FILES) if t.conflicts)
    graph = build_graph(conflicted)
    assert {d["kind"] for _, d in graph.nodes(data=True)} == {"source", "claim", "factor", "decision"}
    assert {d["kind"] for _, _, d in graph.edges(data=True)} == {"derived_from", "supports", "contradicts"}
    for claim in conflicted.claims:
        assert graph.has_edge(claim.claim_id, claim.source_id)
    payload = graph_payload(conflicted)
    json.dumps(payload)  # plain JSON, ready for the web interface
    assert len(payload["nodes"]) == graph.number_of_nodes()
    assert len(payload["edges"]) == graph.number_of_edges()
    assert all({"id", "kind", "label", "sublabel", "detail", "verified"} <= set(node) for node in payload["nodes"])
    ids = {node["id"] for node in payload["nodes"]}
    assert all(edge["source"] in ids and edge["target"] in ids for edge in payload["edges"])


def test_split_is_seeded_and_25_15():
    ids = [c.case_id for c in FILES]
    feedback, held_out = split_cases(ids, 7)
    assert (len(feedback), len(held_out)) == (25, 15)
    assert set(feedback) | set(held_out) == set(ids) and not set(feedback) & set(held_out)
    assert split_cases(ids, 7) == (feedback, held_out)
    assert split_cases(ids, 8) != (feedback, held_out)


def test_experiment_is_reproducible_and_internally_consistent(tmp_path):
    save_cases(CASES, tmp_path / "cases")
    first = run_experiment(7, "regex", tmp_path / "a.db", tmp_path / "cases")
    second = run_experiment(7, "regex", tmp_path / "b.db", tmp_path / "cases")
    for key in ("before", "after", "feedback_phase", "attribution", "calibrator", "reliability_history"):
        assert first[key] == second[key], key

    assert first["data"] == "simulated"
    assert first["before"]["n_cases"] == first["after"]["n_cases"] == 15
    assert first["feedback_phase"]["outcomes_recorded"] == 25
    assert set(first["before"]["reliability"].values()) == {0.8}  # BEFORE really is the prior
    for phase in (first["before"], first["after"]):
        assert phase["n_correct"] + phase["n_wrong"] == phase["n_decided"]
        assert phase["refer_rate"] == pytest.approx(1 - phase["n_decided"] / 15, abs=1e-4)
        assert sum(phase["wrong_decision_causes"].values()) == phase["n_wrong"]
        assert 0 <= phase["brier_score"] <= 1
    assert len(first["reliability_history"]) == 25 * 4  # one step per recorded outcome
    assert "Before feedback" in format_table(first)
    assert "| Metric | Before feedback | After feedback |" in format_markdown(first)


def test_feedback_singles_out_the_planted_unreliable_source(tmp_path):
    """The simulator inflates income in employer letters. The agreement rule should catch that source
    without seeing the ground truth, and every recorded outcome should say what it changed."""
    save_cases(CASES, tmp_path / "cases")
    metrics = run_experiment(7, "regex", tmp_path / "x.db", tmp_path / "cases")
    assert metrics["reliability_rules"] == ["agreement"]
    after = metrics["after"]["reliability"]
    assert min(after, key=after.get) == "employer_letter"
    assert after["employer_letter"] < 0.8 < after["bank_statement"]
