"""Before/after experiment: does the feedback loop help on cases it never saw?

Run:  python -m trustchain.evaluate

1. Split the cases once by seed: 25 for feedback, 15 held out.
2. Run the held-out cases BEFORE any feedback (all sources at their prior).
3. Run each feedback case, record its real outcome, update reliability and calibration.
4. Run the same held-out cases AFTER feedback.
5. Write results/metrics.json, print the table and refresh the table in README.md.

Every number is computed here from this run. Nothing is tuned to look good:
if AFTER is worse than BEFORE, that is what gets written.
"""
from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

from trustchain import config
from trustchain.attribution import attribute
from trustchain.config import (
    CASES_DIR,
    CONFLICT_GAP_PCT,
    DB_PATH,
    DEFAULT_SEED,
    FEEDBACK_SHARE,
    METRICS_PATH,
    POLICY_VERSION,
    README_PATH,
    SOURCE_TYPES,
)
from trustchain.conflicts import gap_pct
from trustchain.extractor import resolve_mode
from trustchain.feedback import lean_was_correct, make_outcome
from trustchain.pipeline import record_outcome, run_case
from trustchain.schemas import CaseFile, DecisionTrace, GroundTruth
from trustchain.simulator import load_case_files, load_ground_truth
from trustchain.store import Store, now_iso
from trustchain.trace import clear_trace_files, save_trace_json

README_START, README_END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"


def split_cases(case_ids: list[str], seed: int) -> tuple[list[str], list[str]]:
    """One seeded shuffle. Returns (feedback ids in arrival order, held-out ids)."""
    ids = sorted(case_ids)
    random.Random(seed).shuffle(ids)
    n_feedback = round(len(ids) * FEEDBACK_SHARE)
    return ids[:n_feedback], sorted(ids[n_feedback:])


def _income_conflict_check(trace: DecisionTrace, truth: GroundTruth) -> bool | None:
    """For an income conflict: was the trusted claim a true one (within the conflict gap of the true income)?

    Honest documents carry about 1% noise, so between two honest claims either one counts as true.
    """
    conflict = next((c for c in trace.conflicts if c.field == "monthly_income"), None)
    if conflict is None:
        return None
    trusted = next(c for c in trace.claims if c.claim_id == conflict.trusted_claim_id)
    return gap_pct(float(trusted.value), truth.profile["monthly_income"]) <= CONFLICT_GAP_PCT


def run_held_out(cases: list[CaseFile], truths: dict[str, GroundTruth], store: Store, mode: str) -> tuple[dict, list[dict]]:
    """Run the held-out cases with the store's current state and score them against the truth.

    The outcomes are attached to the saved traces for display, but they are NOT
    recorded as feedback: the held-out cases never change reliability or calibration.
    """
    rows: list[dict] = []
    causes: Counter[str] = Counter()
    for case in cases:
        truth = truths[case.case_id]
        trace = run_case(case, store, mode)
        trace.outcome = make_outcome(trace, truth.outcome)
        trace.attribution = attribute(trace, store.reliability())
        store.save_trace(trace)
        save_trace_json(trace)
        if trace.attribution:
            causes[trace.attribution.cause] += 1
        rows.append(
            {
                "case_id": case.case_id,
                "actual": truth.outcome,
                "decision": trace.decision,
                "p_approve": trace.p_approve,
                "raw_confidence": trace.raw_confidence,
                "confidence": trace.calibrated_confidence,
                "was_correct": trace.outcome.was_correct,
                "lean_correct": lean_was_correct(trace, truth.outcome),
                "income_conflict_resolved_to_truth": _income_conflict_check(trace, truth),
                "cause": trace.attribution.cause if trace.attribution else None,
            }
        )

    decided = [r for r in rows if r["decision"] != "refer"]
    correct = [r for r in decided if r["was_correct"]]
    income_conflicts = [r for r in rows if r["income_conflict_resolved_to_truth"] is not None]
    metrics = {
        "n_cases": len(rows),
        "n_decided": len(decided),
        "n_correct": len(correct),
        "n_wrong": len(decided) - len(correct),
        "accuracy_on_decided": round(len(correct) / len(decided), 4) if decided else None,
        "refer_rate": round(1 - len(decided) / len(rows), 4),
        # Brier score: mean squared gap between the confidence and whether the leaning verdict was right.
        "brier_score": round(sum((r["confidence"] - r["lean_correct"]) ** 2 for r in rows) / len(rows), 4),
        "mean_confidence": round(sum(r["confidence"] for r in rows) / len(rows), 4),
        "lean_accuracy": round(sum(r["lean_correct"] for r in rows) / len(rows), 4),
        "income_conflicts": len(income_conflicts),
        "income_conflicts_resolved_to_truth": sum(r["income_conflict_resolved_to_truth"] for r in income_conflicts),
        "wrong_decision_causes": dict(sorted(causes.items())),
        "reliability": store.reliability(),
    }
    return metrics, rows


def run_experiment(
    seed: int = DEFAULT_SEED,
    extractor_mode: str | None = None,
    db_path: Path = DB_PATH,
    cases_dir: Path = CASES_DIR,
) -> dict:
    """Run the whole before/after experiment. Resets the store first."""
    mode = resolve_mode(extractor_mode)
    cases = load_case_files(cases_dir)
    if not cases:
        raise SystemExit("No cases found. Run:  python -m trustchain.simulator --n 40 --seed 7")
    by_id = {c.case_id: c for c in cases}
    truths = {c.case_id: load_ground_truth(c.case_id, cases_dir) for c in cases}
    feedback_ids, held_out_ids = split_cases(list(by_id), seed)
    held_out = [by_id[i] for i in held_out_ids]

    store = Store(db_path)
    store.reset()
    clear_trace_files()

    # BEFORE: held-out cases, priors only.
    before, before_rows = run_held_out(held_out, truths, store, mode)

    # FEEDBACK: outcomes arrive one at a time, in the shuffled order.
    feedback_causes: Counter[str] = Counter()
    feedback_decided = 0
    for case_id in feedback_ids:
        run_case(by_id[case_id], store, mode)
        trace = record_outcome(case_id, truths[case_id].outcome, store, cases, mode)
        feedback_decided += trace.decision != "refer"
        if trace.attribution:
            feedback_causes[trace.attribution.cause] += 1

    # AFTER: the same held-out cases, with learned reliability and calibration.
    after, after_rows = run_held_out(held_out, truths, store, mode)

    wrong_causes = feedback_causes + Counter(after["wrong_decision_causes"])
    n_wrong = sum(wrong_causes.values())
    calibrator = store.calibrator()
    planted = [t.planted for t in truths.values()]
    metrics = {
        "generated_at": now_iso(),
        "data": "simulated",
        "seed": seed,
        "extractor": mode,
        "policy_version": POLICY_VERSION,
        "reliability_rules": reliability_rules(),
        "n_cases": len(cases),
        "feedback_case_ids": feedback_ids,
        "held_out_case_ids": held_out_ids,
        "simulation": {
            "defaulted": sum(t.outcome == "defaulted" for t in truths.values()),
            "employer_income_inflated": sum(bool(p["employer_income_inflated"]) for p in planted),
            "missing_document": sum(p["missing_document"] is not None for p in planted),
            "stale_bank_statement": sum(bool(p["stale_bank_statement"]) for p in planted),
        },
        "before": before,
        "after": after,
        "feedback_phase": {
            "outcomes_recorded": len(feedback_ids),
            "decided": feedback_decided,
            "referred": len(feedback_ids) - feedback_decided,
            "wrong": sum(feedback_causes.values()),
            "wrong_decision_causes": dict(sorted(feedback_causes.items())),
        },
        "attribution": {
            "wrong_decisions": n_wrong,  # feedback phase + held-out after feedback
            "causes": dict(sorted(wrong_causes.items())),
            # share labelled with something more specific than the 'policy_weights' fallback
            "specific_cause_share": round(1 - wrong_causes["policy_weights"] / n_wrong, 4) if n_wrong else None,
        },
        "calibrator": calibrator.model_dump() if calibrator else None,
        "reliability_history": store.reliability_history(),
        "held_out_detail": [
            {"case_id": b["case_id"], "actual": b["actual"], "before": b, "after": a}
            for b, a in zip(before_rows, after_rows)
        ],
    }
    store.close()
    return metrics


def reliability_rules() -> list[str]:
    """Which rules update source reliability in this run (see trustchain/feedback.py)."""
    return ["agreement", "outcome"] if config.OUTCOME_UPDATES else ["agreement"]


# --- reporting -------------------------------------------------------------
def _show(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def metric_rows(metrics: dict) -> list[tuple[str, str, str]]:
    """(metric, before, after) rows, shared by the console table, the README and the app."""
    b, a = metrics["before"], metrics["after"]
    rows = [
        ("Held-out cases", _show(b["n_cases"]), _show(a["n_cases"])),
        ("Decided automatically (approve or reject)", _show(b["n_decided"]), _show(a["n_decided"])),
        ("Accuracy on decided cases", _acc(b), _acc(a)),
        ("Refer rate", _show(b["refer_rate"]), _show(a["refer_rate"])),
        ("Brier score of confidence (lower is better)", _show(b["brier_score"]), _show(a["brier_score"])),
        ("Mean confidence", _show(b["mean_confidence"]), _show(a["mean_confidence"])),
        ("Share of cases where the score leaned the right way", _show(b["lean_accuracy"]), _show(a["lean_accuracy"])),
        ("Income conflicts where the trusted claim was the true one", _frac(b), _frac(a)),
    ]
    for source_type in SOURCE_TYPES:
        rows.append((f"Reliability: {source_type}", _show(b["reliability"][source_type]), _show(a["reliability"][source_type])))
    return rows


def _acc(m: dict) -> str:
    if not m["n_decided"]:
        return "n/a (none decided)"
    return f"{m['accuracy_on_decided']:.3f} ({m['n_correct']}/{m['n_decided']})"


def _frac(m: dict) -> str:
    return f"{m['income_conflicts_resolved_to_truth']}/{m['income_conflicts']}"


def format_table(metrics: dict) -> str:
    rows = [("Metric", "Before feedback", "After feedback")] + metric_rows(metrics)
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def format_markdown(metrics: dict) -> str:
    att, phase = metrics["attribution"], metrics["feedback_phase"]
    lines = [
        f"Simulated data. Seed {metrics['seed']}, extractor `{metrics['extractor']}`, policy {metrics['policy_version']}, "
        f"{metrics['n_cases']} cases: {phase['outcomes_recorded']} used for feedback, {metrics['before']['n_cases']} held out. "
        f"Reliability rules: {' + '.join(metrics.get('reliability_rules', ['outcome']))}. "
        f"Generated {metrics['generated_at']} by `python -m trustchain.evaluate`.",
        "",
        "| Metric | Before feedback | After feedback |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {name} | {before} | {after} |" for name, before, after in metric_rows(metrics)]
    causes = ", ".join(f"{cause} {count}" for cause, count in att["causes"].items()) or "none"
    share = "n/a" if att["specific_cause_share"] is None else f"{att['specific_cause_share']:.0%}"
    sim = metrics["simulation"]
    reliability = metrics["after"]["reliability"]
    lowest = min(reliability.values())
    lowest_types = ", ".join(f"`{t}`" for t, value in reliability.items() if value == lowest)
    lines += [
        "",
        f"Planted in the {metrics['n_cases']} cases: employer letter inflates income in {sim['employer_income_inflated']}, "
        f"one document is missing in {sim['missing_document']}, the bank statement is stale in {sim['stale_bank_statement']}. "
        f"{sim['defaulted']} of the loans defaulted.",
        "",
        f"The planted unreliable source type, `employer_letter`, went from "
        f"{metrics['before']['reliability']['employer_letter']:.3f} to {reliability['employer_letter']:.3f}. "
        f"Lowest reliability after feedback: {lowest_types} ({lowest:.3f}).",
        "",
        f"Feedback phase: {phase['decided']} of {phase['outcomes_recorded']} cases were decided automatically "
        f"({phase['referred']} referred), and {phase['wrong']} of those decisions {'was' if phase['wrong'] == 1 else 'were'} wrong.",
        "",
        f"Error attribution over the {att['wrong_decisions']} wrong decisions (feedback phase plus held-out after feedback): "
        f"{causes}. Share given a cause more specific than the `policy_weights` fallback: {share}.",
    ]
    return "\n".join(lines)


def update_readme(metrics: dict, path: Path = README_PATH) -> bool:
    """Replace the block between the RESULTS markers. Returns False if there is nothing to update."""
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(README_START) + r".*?" + re.escape(README_END), re.DOTALL)
    if not pattern.search(text):
        return False
    block = f"{README_START}\n{format_markdown(metrics)}\n{README_END}"
    path.write_text(pattern.sub(lambda _: block, text), encoding="utf-8")
    return True


def save_metrics(metrics: dict, path: Path = METRICS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def run_sensitivity(n: int, seed: int = DEFAULT_SEED) -> dict:
    """Repeat the experiment on n freshly simulated cases, entirely inside a temp folder.

    A robustness check: 15 held-out cases is a small sample, so this shows whether a
    result survives more data. It leaves data/, the database and results/ untouched.
    """
    import tempfile

    from trustchain.simulator import generate_cases, save_cases

    tmp = Path(tempfile.mkdtemp(prefix="trustchain_sensitivity_"))
    save_cases(generate_cases(n, seed), tmp / "cases")
    return run_in_temp_folder(seed, tmp / "cases", tmp)


def run_in_temp_folder(seed: int, cases_dir: Path, tmp: Path | None = None) -> dict:
    """Run the experiment with its database and traces in a temp folder, so nothing real is touched."""
    import tempfile

    import trustchain.trace as trace_module

    tmp = tmp or Path(tempfile.mkdtemp(prefix="trustchain_compare_"))
    real_traces_dir = trace_module.TRACES_DIR
    trace_module.TRACES_DIR = tmp / "traces"
    try:
        return run_experiment(seed, "regex", tmp / "experiment.db", cases_dir)
    finally:
        trace_module.TRACES_DIR = real_traces_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Before/after feedback experiment.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--extractor", choices=["regex", "llm"], default=None)
    parser.add_argument("--no-readme", action="store_true", help="do not refresh the results table in README.md")
    parser.add_argument(
        "--sensitivity",
        type=int,
        metavar="N",
        help="robustness check: rerun on N fresh simulated cases in a temp folder; saves nothing",
    )
    parser.add_argument(
        "--outcome-rule",
        action="store_true",
        help="comparison: also update reliability with the outcome rule (off in policy v1); saves nothing",
    )
    args = parser.parse_args()
    if args.outcome_rule:
        config.OUTCOME_UPDATES = True

    if args.sensitivity:
        metrics = run_sensitivity(args.sensitivity, args.seed)
        print(
            f"Sensitivity check on {metrics['n_cases']} fresh simulated cases (seed {args.seed}, regex extractor, "
            f"reliability rules: {' + '.join(metrics['reliability_rules'])})."
        )
        print(f"Planted problems: {metrics['simulation']}\n")
        print(format_table(metrics))
        print(f"\nFeedback phase: {metrics['feedback_phase']}")
        print(f"Wrong-decision causes: {metrics['attribution']['causes']}")
        print("Nothing was saved. All applicant data is simulated.")
        return

    if args.outcome_rule:
        metrics = run_in_temp_folder(args.seed, CASES_DIR)
        rules = " + ".join(metrics["reliability_rules"])
        print(f"Comparison run with reliability rules: {rules} (seed {args.seed}, regex extractor).\n")
        print(format_table(metrics))
        print(f"\nWrong-decision causes: {metrics['attribution']['causes']}")
        print("Nothing was saved. All applicant data is simulated.")
        return

    metrics = run_experiment(args.seed, args.extractor)
    save_metrics(metrics)
    print(format_table(metrics))
    att = metrics["attribution"]
    print(f"\nWrong decisions (feedback phase + held-out after): {att['wrong_decisions']}  causes: {att['causes']}")
    print(f"Saved {METRICS_PATH}")
    if not args.no_readme and update_readme(metrics):
        print(f"Refreshed the results table in {README_PATH}")
    print("All applicant data is simulated.")


if __name__ == "__main__":
    main()
