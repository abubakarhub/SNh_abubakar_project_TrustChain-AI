// The left rail: brand, the case list, and the learned state with its two global actions.
import { useEffect, useRef, useState } from "react";

import type { Overview } from "../api";
import { words } from "../format";
import { Meter } from "./bits";

interface Props {
  overview: Overview;
  caseId: string;
  busy: string | null;
  onSelect: (caseId: string) => void;
  onExperiment: () => void;
  onReset: () => void;
}

export default function Rail({ overview, caseId, busy, onSelect, onExperiment, onReset }: Props) {
  const [confirmReset, setConfirmReset] = useState(false);
  const selected = useRef<HTMLButtonElement | null>(null);
  const run = overview.cases.filter((c) => c.decision !== null).length;

  // A reset wipes what was learned, so it takes two clicks. The second must come within 4 seconds.
  useEffect(() => {
    if (!confirmReset) return;
    const timer = window.setTimeout(() => setConfirmReset(false), 4000);
    return () => window.clearTimeout(timer);
  }, [confirmReset]);

  useEffect(() => {
    selected.current?.scrollIntoView({ block: "nearest" });
  }, [caseId]);

  return (
    <aside className="rail" aria-label="Cases and learned state">
      <div>
        <div className="brand">
          <div className="brand__mark" aria-hidden="true" />
          <div>
            <div className="brand__name">TrustChain AI</div>
            <p className="brand__tag">A decision engine that shows its work and learns from outcomes.</p>
          </div>
        </div>
        <p className="hint" style={{ marginTop: "0.7rem" }}>
          Built by {overview.author} for SNH'26, AI track (SNH-AI-05).
        </p>
      </div>

      <div className="rail__head">
        <h2 className="rail__title">Cases</h2>
        <span className="hint">
          {run} of {overview.cases.length} run
        </span>
      </div>
      <ul className="cases">
        {overview.cases.map((item) => {
          const current = item.case_id === caseId;
          return (
            <li key={item.case_id}>
              <button
                type="button"
                className="case"
                ref={current ? selected : undefined}
                aria-current={current ? "true" : undefined}
                onClick={() => onSelect(item.case_id)}
              >
                <span className="case__id">{item.case_id}</span>
                {item.was_correct === false && <span className="case__wrong">wrong</span>}
                <span className={`case__state tone-${item.decision ?? "muted"}`}>{item.decision ?? "not run"}</span>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="rail__learned">
        <h2 className="rail__title">Source reliability now</h2>
        <div className="rel">
          {overview.reliability.map((row) => (
            <div key={row.source_type} className="rel__row">
              <div className="rel__top">
                <span>{words(row.source_type)}</span>
                <span className="mono">{row.reliability.toFixed(2)}</span>
              </div>
              <Meter
                value={row.reliability}
                tick={overview.prior_reliability}
                label={`${words(row.source_type)} reliability ${row.reliability.toFixed(2)}`}
              />
            </div>
          ))}
        </div>
        <p className="hint">The tick marks the starting value, {overview.prior_reliability.toFixed(2)}.</p>
        <button type="button" className="btn btn--block" disabled={busy !== null} onClick={onExperiment}>
          {busy === "experiment" ? "Running experiment…" : "Run experiment"}
        </button>
        <p className="hint">Resets the learned state, then runs the before-and-after experiment on all cases.</p>
        <button
          type="button"
          className={confirmReset ? "btn btn--block btn--danger" : "btn btn--block"}
          disabled={busy !== null}
          onClick={() => {
            if (confirmReset) {
              setConfirmReset(false);
              onReset();
            } else {
              setConfirmReset(true);
            }
          }}
        >
          {confirmReset ? "Click again to confirm" : "Reset learned state"}
        </button>
      </div>
    </aside>
  );
}
