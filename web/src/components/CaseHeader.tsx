// The top of the page for one case: its name, its documents and the two per-case actions.
import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";

import type { CaseSummary, Extractor, OutcomeChoice, Overview } from "../api";
import { caseTitle, words } from "../format";
import ThemeSwitch from "./ThemeSwitch";

export interface Status {
  id: number;
  text: string;
  tone: "ok" | "error";
}

interface Props {
  overview: Overview;
  summary: CaseSummary;
  extractor: Extractor;
  busy: string | null;
  status: Status | null;
  onExtractor: (mode: Extractor) => void;
  onRun: () => void;
  onRecord: (actual: OutcomeChoice) => void;
}

export default function CaseHeader({ overview, summary, extractor, busy, status, onExtractor, onRun, onRecord }: Props) {
  const [choice, setChoice] = useState<OutcomeChoice>("simulated");
  const hasRun = summary.decision !== null;
  const present = overview.source_types.filter((type) => summary.documents.includes(type));
  const missing = overview.source_types.filter((type) => !summary.documents.includes(type));
  const recorded = summary.outcome_recorded;

  let hint = "Regex extractor: reads the documents with patterns, no API key needed.";
  if (extractor === "llm") {
    hint = overview.llm.configured
      ? `LLM extractor: ${overview.llm.model}. Answers are cached on the server.`
      : "No LLM key on the server: cached answers are used if present, otherwise the regex extractor.";
  }
  if (!hasRun) hint += " Run the case before recording its outcome.";
  else if (recorded) hint += ` Outcome recorded: ${summary.outcome}. Each outcome counts once.`;
  else if (summary.outcome) hint += ` Held out in the experiment: its outcome (${summary.outcome}) is shown, but was not used as feedback.`;

  return (
    <header className="head">
      <div className="head__top">
        <p className="label">Loan application review, simulated file</p>
        <ThemeSwitch />
      </div>
      <h1 className="head__title">{caseTitle(summary.case_id)}</h1>
      <p className="docs">
        <span className="label">Documents in this file:</span> {present.map(words).join(", ")}.
        {missing.length > 0 && <span className="docs__missing"> Missing: {missing.map(words).join(", ")}.</span>}
      </p>

      <div className="actions">
        <div className="segmented" role="group" aria-label="Extractor">
          <button type="button" aria-pressed={extractor === "regex"} onClick={() => onExtractor("regex")}>
            Regex
          </button>
          <button type="button" aria-pressed={extractor === "llm"} onClick={() => onExtractor("llm")}>
            LLM
          </button>
        </div>
        <button type="button" className="btn btn--primary" disabled={busy !== null} onClick={onRun}>
          {busy === "run" ? "Running…" : hasRun ? "Run again" : "Run case"}
        </button>
        <span className="actions__gap" aria-hidden="true" />
        <label>
          <span className="sr-only">Actual outcome</span>
          <select className="select" value={choice} onChange={(event) => setChoice(event.target.value as OutcomeChoice)}>
            <option value="simulated">Simulated outcome</option>
            <option value="repaid">Repaid</option>
            <option value="defaulted">Defaulted</option>
          </select>
        </label>
        <button type="button" className="btn" disabled={busy !== null || !hasRun || recorded} onClick={() => onRecord(choice)}>
          {busy === "record" ? "Recording…" : "Record outcome"}
        </button>
      </div>
      <p className="hint">{hint}</p>

      <div className="status-slot" aria-live="polite">
        <AnimatePresence mode="wait" initial={false}>
          {status && (
            <motion.p
              key={status.id}
              className={`status status--${status.tone}`}
              initial={{ opacity: 0, transform: "translateY(4px)" }}
              animate={{ opacity: 1, transform: "translateY(0px)" }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
            >
              {status.text}
            </motion.p>
          )}
        </AnimatePresence>
      </div>
    </header>
  );
}
