// Verdict: the decision, its two numbers, the plain explanation, and anything a reviewer must notice.
import type { Policy, Trace } from "../api";
import { Meter } from "../components/bits";
import { clamp01, sentence, VERDICT_WORDS, words } from "../format";

interface NoteItem {
  tone: "approve" | "reject" | "refer" | "plain";
  title: string;
  body: string;
}

function notesFor(trace: Trace): NoteItem[] {
  const notes: NoteItem[] = [];
  if (trace.outcome) {
    const title = `Actual outcome: ${trace.outcome.actual}`;
    if (trace.outcome.was_correct === null) {
      notes.push({ tone: "plain", title, body: "The case was referred, so no automatic verdict was scored." });
    } else if (trace.outcome.was_correct) {
      notes.push({ tone: "approve", title, body: "The verdict was right." });
    } else {
      notes.push({ tone: "reject", title, body: "The verdict was wrong. See the Error attribution tab." });
    }
  }
  for (const conflict of trace.conflicts) {
    notes.push({
      tone: "reject",
      title: `Conflict on ${words(conflict.field)}`,
      body: `${conflict.gap_pct.toFixed(0)}% gap across ${conflict.claim_ids.join(", ")}. Resolution: ${conflict.resolution}.`,
    });
  }
  if (trace.missing.length > 0) {
    notes.push({ tone: "refer", title: "Missing information", body: `${trace.missing.map(words).join(", ")}.` });
  }
  if (trace.missing_documents.length > 0) {
    notes.push({ tone: "refer", title: "Missing documents", body: `${trace.missing_documents.map(words).join(", ")}.` });
  }
  const stale = trace.sources.filter((s) => s.stale).map((s) => `${s.source_id} ${words(s.type)} (${s.timestamp})`);
  if (stale.length > 0) {
    notes.push({ tone: "refer", title: "Stale document, counted at half weight", body: `${stale.join(", ")}.` });
  }
  if (trace.unverified_claim_ids.length > 0) {
    notes.push({
      tone: "refer",
      title: "Ignored claims",
      body: `Quote not found in the source: ${trace.unverified_claim_ids.join(", ")}.`,
    });
  }
  if (trace.conflicts.length + trace.missing.length + stale.length + trace.unverified_claim_ids.length === 0) {
    notes.push({ tone: "approve", title: "Clean evidence", body: "No conflicts between sources and no missing information." });
  }
  return notes;
}

export default function VerdictTab({ trace, policy }: { trace: Trace; policy: Policy }) {
  const reason = trace.policy ? `${sentence(trace.policy.applied.split(": ").slice(1).join(": "))}.` : null;
  const score = trace.p_approve;
  const confidence = trace.calibrated_confidence;

  return (
    <div className="verdict-grid">
      <div className={`verdict tone-${trace.decision}`}>
        <p className="label">Verdict</p>
        <h2 className="verdict__word">{VERDICT_WORDS[trace.decision]}</h2>
        {reason && <p className="verdict__rule">{reason}</p>}

        <div className="stats">
          <div>
            <p className="label">Approval score</p>
            <p className="stat__value">{score.toFixed(2)}</p>
            <div
              className="scale"
              role="img"
              aria-label={`Approval score ${score.toFixed(2)}. Reject up to ${policy.reject_at.toFixed(2)}, approve from ${policy.approve_at.toFixed(2)}.`}
            >
              <div className="scale__zone scale__zone--reject" style={{ width: `${policy.reject_at * 100}%` }} />
              <div className="scale__zone scale__zone--approve" style={{ width: `${(1 - policy.approve_at) * 100}%` }} />
              <div className="scale__pin" style={{ transform: `translateX(${(clamp01(score) * 100).toFixed(1)}%)` }} />
            </div>
            <div className="scale__legend">
              <span>reject</span>
              <span>refer</span>
              <span>approve</span>
            </div>
          </div>
          <div>
            <p className="label">Confidence</p>
            <p className="stat__value">{confidence.toFixed(2)}</p>
            <Meter
              value={confidence}
              tick={policy.min_confidence}
              low={confidence < policy.min_confidence}
              label={`Confidence ${confidence.toFixed(2)}. An automatic verdict needs ${policy.min_confidence.toFixed(2)}.`}
            />
            <div className="scale__legend">
              <span>0</span>
              <span>needs {policy.min_confidence.toFixed(2)}</span>
              <span>1</span>
            </div>
          </div>
        </div>

        <p className="verdict__foot">
          Raw confidence {trace.raw_confidence.toFixed(2)}. Calibration: {trace.calibration}.
        </p>
      </div>

      <div>
        <div className="why">
          <p className="label">Why</p>
          <p className="why__text">{trace.explanation}</p>
          <p className="hint">
            Written by {trace.explanation_by === "llm" ? "the LLM" : "a template"}, from the decision trace only. The
            verdict itself is plain Python.
          </p>
        </div>
        <div className="notes">
          {notesFor(trace).map((note) => (
            <div key={`${note.title}:${note.body}`} className={`note tone-${note.tone}`}>
              <p className="note__title">{note.title}</p>
              <p className="note__body">{note.body}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
