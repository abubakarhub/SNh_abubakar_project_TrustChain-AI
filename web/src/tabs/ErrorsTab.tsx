// Error attribution: for each wrong decision, which claims misled it and the named cause.
import { useState } from "react";

import type { ErrorCase } from "../api";
import { Empty, Section, Table } from "../components/bits";
import { amount, CAUSE_WORDS, signed } from "../format";

export default function ErrorsTab({ errors, currentCase }: { errors: ErrorCase[]; currentCase: string }) {
  const [picked, setPicked] = useState<string | null>(null);

  if (errors.length === 0) {
    return (
      <Empty
        title="No wrong decisions yet"
        text="A decision appears here once its recorded outcome shows it was wrong. Record outcomes, or press Run experiment in the left rail."
      />
    );
  }

  // Show the picked case, else the case open on the page if it was wrong, else the first one.
  const shown =
    errors.find((error) => error.case_id === picked) ?? errors.find((error) => error.case_id === currentCase) ?? errors[0];
  const counts = new Map<string, number>();
  for (const error of errors) counts.set(error.cause, (counts.get(error.cause) ?? 0) + 1);
  const causes = [...counts.entries()].map(([cause, count]) => `${(CAUSE_WORDS[cause] ?? cause).toLowerCase()} ${count}`);

  return (
    <div>
      <p>
        {errors.length} wrong {errors.length === 1 ? "decision" : "decisions"} so far. Main causes: {causes.join(", ")}.
      </p>

      <div className="picker" role="group" aria-label="Wrong decisions">
        {errors.map((error) => (
          <button
            key={error.case_id}
            type="button"
            aria-pressed={error.case_id === shown.case_id}
            onClick={() => setPicked(error.case_id)}
          >
            {error.case_id}
          </button>
        ))}
      </div>

      <dl className="facts">
        <div className={`tone-${shown.decision}`}>
          <dt>Decided</dt>
          <dd>{shown.decision}</dd>
        </div>
        <div>
          <dt>Actual outcome</dt>
          <dd>{shown.actual}</dd>
        </div>
        <div>
          <dt>Main cause</dt>
          <dd>{CAUSE_WORDS[shown.cause] ?? shown.cause}</dd>
        </div>
      </dl>
      <p style={{ maxWidth: "75ch" }}>{shown.detail}</p>

      <Section title="Claims that pushed towards the wrong verdict, strongest first">
        {shown.misleading.length > 0 ? (
          <Table
            label="Misleading claims"
            rows={shown.misleading}
            rowKey={(claim) => claim.claim_id}
            columns={[
              { header: "Rank", cell: (claim) => claim.rank, kind: "num" },
              { header: "Claim", cell: (claim) => claim.claim_id, kind: "code" },
              { header: "Field", cell: (claim) => claim.field, kind: "code" },
              { header: "Value", cell: (claim) => amount(claim.value), kind: "num" },
              { header: "Source", cell: (claim) => `${claim.source_id} ${claim.source_type}` },
              { header: "Push in the wrong direction", cell: (claim) => claim.push.toFixed(4), kind: "num" },
              { header: "Exact quote", cell: (claim) => claim.quote },
            ]}
          />
        ) : (
          <p className="hint">No single claim pushed towards the wrong verdict.</p>
        )}
        <p className="hint section__note">
          Each factor's contribution is split equally across the claims it used. All claim pushes in this trace:{" "}
          {Object.entries(shown.pushes)
            .map(([claimId, push]) => `${claimId} ${signed(push)}`)
            .join(", ")}
          . Causes are checked in this order: unreliable source, conflict resolved wrongly, missing information, policy
          threshold, policy weights.
        </p>
      </Section>
    </div>
  );
}
