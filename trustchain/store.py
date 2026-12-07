"""SQLite storage: cases, traces, outcomes, source reliability and its history.

One small file database (data/trustchain.db). It holds everything the system
has learned, so deleting it (or calling reset) returns the system to its priors.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from trustchain.config import DB_PATH, PRIOR_ALPHA, PRIOR_BETA, SOURCE_TYPES
from trustchain.confidence import Calibrator
from trustchain.schemas import CaseFile, DecisionTrace

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY, source_types TEXT NOT NULL, first_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS traces (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT UNIQUE NOT NULL, case_id TEXT NOT NULL,
    created_at TEXT NOT NULL, decision TEXT NOT NULL, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS outcomes (
    case_id TEXT PRIMARY KEY, actual TEXT NOT NULL, trace_id TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reliability (
    source_type TEXT PRIMARY KEY, alpha REAL NOT NULL, beta REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reliability_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, step INTEGER NOT NULL, case_id TEXT NOT NULL,
    source_type TEXT NOT NULL, alpha REAL NOT NULL, beta REAL NOT NULL, reliability REAL NOT NULL);
CREATE TABLE IF NOT EXISTS calibration (
    id INTEGER PRIMARY KEY CHECK (id = 1), a REAL NOT NULL, b REAL NOT NULL, n INTEGER NOT NULL);
"""
TABLES = ("cases", "traces", "outcomes", "reliability", "reliability_history", "calibration")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str = DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self._create()

    def _create(self) -> None:
        self.db.executescript(SCHEMA)
        for source_type in SOURCE_TYPES:  # every source type starts at the prior
            self.db.execute(
                "INSERT OR IGNORE INTO reliability VALUES (?, ?, ?)", (source_type, PRIOR_ALPHA, PRIOR_BETA)
            )
        self.db.commit()

    def reset(self) -> None:
        """Forget everything learned: traces, outcomes, reliability, calibration."""
        for table in TABLES:
            self.db.execute(f"DROP TABLE IF EXISTS {table}")
        self.db.commit()
        self._create()

    def close(self) -> None:
        self.db.close()

    # --- cases and traces --------------------------------------------------
    def register_case(self, case: CaseFile) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO cases VALUES (?, ?, ?)",
            (case.case_id, json.dumps([s.type for s in case.sources]), now_iso()),
        )
        self.db.commit()

    def save_trace(self, trace: DecisionTrace) -> None:
        """Save a trace. Saving the same trace_id again replaces it and makes it the latest."""
        self.db.execute(
            "INSERT OR REPLACE INTO traces (trace_id, case_id, created_at, decision, json) VALUES (?, ?, ?, ?, ?)",
            (trace.trace_id, trace.case_id, trace.created_at, trace.decision, trace.model_dump_json()),
        )
        self.db.commit()

    def latest_trace(self, case_id: str) -> DecisionTrace | None:
        row = self.db.execute(
            "SELECT json FROM traces WHERE case_id = ? ORDER BY seq DESC LIMIT 1", (case_id,)
        ).fetchone()
        return DecisionTrace.model_validate_json(row["json"]) if row else None

    def latest_traces(self) -> list[DecisionTrace]:
        """The most recent trace of every case that has been run."""
        rows = self.db.execute(
            "SELECT json FROM traces WHERE seq IN (SELECT MAX(seq) FROM traces GROUP BY case_id) ORDER BY case_id"
        ).fetchall()
        return [DecisionTrace.model_validate_json(r["json"]) for r in rows]

    # --- outcomes ----------------------------------------------------------
    def save_outcome(self, case_id: str, actual: str, trace_id: str) -> None:
        self.db.execute("INSERT INTO outcomes VALUES (?, ?, ?, ?)", (case_id, actual, trace_id, now_iso()))
        self.db.commit()

    def outcomes(self) -> dict[str, str]:
        """case_id -> 'repaid' | 'defaulted', in the order they were recorded."""
        rows = self.db.execute("SELECT case_id, actual FROM outcomes ORDER BY rowid").fetchall()
        return {r["case_id"]: r["actual"] for r in rows}

    # --- reliability -------------------------------------------------------
    def beta_params(self) -> dict[str, tuple[float, float]]:
        rows = self.db.execute("SELECT * FROM reliability").fetchall()
        return {r["source_type"]: (r["alpha"], r["beta"]) for r in rows}

    def reliability(self) -> dict[str, float]:
        """Current reliability of each source type: the Beta mean alpha / (alpha + beta)."""
        return {t: round(a / (a + b), 4) for t, (a, b) in self.beta_params().items()}

    def update_reliability(self, source_type: str, helped: bool) -> None:
        column = "alpha" if helped else "beta"
        self.db.execute(f"UPDATE reliability SET {column} = {column} + 1 WHERE source_type = ?", (source_type,))
        self.db.commit()

    def log_reliability(self, case_id: str) -> None:
        """Append the current reliability of every source type to the history."""
        step = self.db.execute("SELECT COALESCE(MAX(step), 0) + 1 FROM reliability_history").fetchone()[0]
        for source_type, (alpha, beta) in self.beta_params().items():
            self.db.execute(
                "INSERT INTO reliability_history (step, case_id, source_type, alpha, beta, reliability) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (step, case_id, source_type, alpha, beta, round(alpha / (alpha + beta), 4)),
            )
        self.db.commit()

    def reliability_history(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT step, case_id, source_type, alpha, beta, reliability FROM reliability_history ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]

    # --- calibration -------------------------------------------------------
    def save_calibrator(self, calibrator: Calibrator | None) -> None:
        self.db.execute("DELETE FROM calibration")
        if calibrator is not None:
            self.db.execute("INSERT INTO calibration VALUES (1, ?, ?, ?)", (calibrator.a, calibrator.b, calibrator.n))
        self.db.commit()

    def calibrator(self) -> Calibrator | None:
        row = self.db.execute("SELECT a, b, n FROM calibration").fetchone()
        return Calibrator(a=row["a"], b=row["b"], n=row["n"]) if row else None
