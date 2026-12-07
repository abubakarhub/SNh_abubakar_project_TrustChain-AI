// Audit trail: everything behind the verdict, in the order of the problem statement's chain.
import { traceDownloadUrl, type CaseDetail, type Claim, type Factor, type Policy, type Trace } from "../api";
import { Fold, Section, Table, type Column } from "../components/bits";
import { amount, signed, VERDICT_WORDS, words } from "../format";

interface Step {
  name: string;
  value: string;
  tone?: "approve" | "reject" | "refer";
}

/** The seven steps named in the problem statement, filled in from this trace. */
function chainFor(trace: Trace): Step[] {
  const checks = trace.policy?.checks ?? [];
  const held = checks.filter((check) => check.passed).length;
  let outcome: Step = { name: "Post-decision outcome", value: "not recorded yet" };
  if (trace.outcome) {
    if (trace.outcome.was_correct === null) outcome.value = `${trace.outcome.actual}, verdict not scored`;
    else if (trace.outcome.was_correct) outcome = { ...outcome, value: `${trace.outcome.actual}, verdict right`, tone: "approve" };
    else outcome = { ...outcome, value: `${trace.outcome.actual}, verdict wrong`, tone: "reject" };
  }
  return [
    { name: "Evidence used", value: `${trace.claims.length} claims from ${trace.sources.length} sources` },
    { name: "Reasoning path", value: `${trace.factors.length} factors, score ${signed(trace.score)}` },
    {
      name: "Uncertainty",
      value: `confidence ${trace.calibrated_confidence.toFixed(2)}${trace.missing.length ? `, ${trace.missing.length} missing` : ""}`,
      tone: trace.missing.length ? "refer" : undefined,
    },
    {
      name: "Conflicting evidence",
      value: `${trace.conflicts.length} conflict${trace.conflicts.length === 1 ? "" : "s"}`,
      tone: trace.conflicts.length ? "reject" : undefined,
    },
    { name: "Policy constraints", value: `${held} of ${checks.length} checks held` },
    { name: "Decision", value: VERDICT_WORDS[trace.decision].toLowerCase(), tone: trace.decision },
    outcome,
  ];
}

function FactorBars({ factors, maxWeight }: { factors: Factor[]; maxWeight: number }) {
  const summary = factors.map((f) => `${words(f.name)} ${signed(f.contribution)}`).join(", ");
  return (
    <div className="bars" role="img" aria-label={`Factor contributions: ${summary}.`}>
      {factors.map((factor) => {
        const share = Math.min(1, Math.abs(factor.contribution) / maxWeight);
        return (
          <div key={factor.name} className="bar">
            <span>{words(factor.name)}</span>
            <span className="bar__track">
              <span
                className={factor.contribution >= 0 ? "bar__fill bar__fill--pos" : "bar__fill bar__fill--neg"}
                style={{ transform: `scaleX(${share.toFixed(4)})` }}
              />
            </span>
            <span className="bar__value">{signed(factor.contribution)}</span>
          </div>
        );
      })}
      <div className="bars__axis">
        <span>towards reject</span>
        <span>towards approve</span>
      </div>
    </div>
  );
}

export default function AuditTab({ detail, trace, policy }: { detail: CaseDetail; trace: Trace; policy: Policy }) {
  const sourceType = new Map(trace.sources.map((s) => [s.source_id, s.type]));
  const usedBy = new Map<string, string[]>();
  for (const factor of trace.factors) {
    for (const claimId of factor.based_on) usedBy.set(claimId, [...(usedBy.get(claimId) ?? []), factor.name]);
  }
  const updates = trace.outcome?.reliability_updates ?? [];

  const claimColumns: Column<Claim>[] = [
    { header: "Claim", cell: (c) => c.claim_id, kind: "code" },
    { header: "Field", cell: (c) => c.field, kind: "code" },
    { header: "Value", cell: (c) => amount(c.value), kind: "num" },
    { header: "Source", cell: (c) => `${c.source_id} ${sourceType.get(c.source_id) ?? ""}` },
    { header: "Exact quote", cell: (c) => c.quote },
    { header: "Quote found", cell: (c) => (c.quote_verified ? "yes" : <span className="flag">no, ignored</span>) },
    { header: "Used by", cell: (c) => usedBy.get(c.claim_id)?.join(", ") ?? "not used" },
  ];

  return (
    <div>
      <ol className="chain" aria-label="Audit chain">
        {chainFor(trace).map((step) => (
          <li key={step.name} className={step.tone ? `step step--flag tone-${step.tone}` : "step"}>
            <div className="step__name">{step.name}</div>
            <div className="step__value">{step.value}</div>
          </li>
        ))}
      </ol>

      <a className="btn btn--primary" href={traceDownloadUrl(trace.case_id)} download={`${trace.trace_id}.json`}>
        Download decision trace (JSON)
      </a>
      <p className="hint section__note">
        Trace {trace.trace_id}, created {trace.created_at}, policy {trace.policy_version}, extractor {trace.extractor}.
      </p>

      <Section title="Claims and where they came from">
        <Table label="Claims" columns={claimColumns} rows={trace.claims} rowKey={(c) => c.claim_id} />
      </Section>

      <Section title="Conflicts">
        {trace.conflicts.length > 0 ? (
          <Table
            label="Conflicts"
            rows={trace.conflicts}
            rowKey={(c) => c.field}
            columns={[
              { header: "Field", cell: (c) => c.field, kind: "code" },
              { header: "Claims", cell: (c) => c.claim_ids.join(", "), kind: "code" },
              { header: "Gap %", cell: (c) => c.gap_pct.toFixed(1), kind: "num" },
              { header: "Trusted", cell: (c) => c.trusted_claim_id, kind: "code" },
              { header: "Resolution", cell: (c) => c.resolution },
            ]}
          />
        ) : (
          <p className="hint">No field differs by more than {policy.conflict_gap_pct}% between sources.</p>
        )}
      </Section>

      <Section title="Factor contributions">
        <div className="split">
          <FactorBars factors={trace.factors} maxWeight={policy.max_weight} />
          <div>
            <Table
              label="Factors"
              rows={trace.factors}
              rowKey={(f) => f.name}
              columns={[
                { header: "Factor", cell: (f) => f.name, kind: "code" },
                { header: "Value", cell: (f) => (f.value === null ? "n/a" : f.value.toFixed(3)), kind: "num" },
                { header: "Signal", cell: (f) => f.signal.toFixed(4), kind: "num" },
                { header: "Weight", cell: (f) => f.weight.toFixed(1), kind: "num" },
                { header: "Contribution", cell: (f) => signed(f.contribution, 4), kind: "num" },
                { header: "Based on", cell: (f) => f.based_on.join(", ") || "nothing", kind: "code" },
                { header: "Note", cell: (f) => f.note },
              ]}
            />
            <p className="hint section__note">
              Score = sum of contributions = {signed(trace.score, 3)}. Approval score = 1 / (1 + exp(-score)) ={" "}
              {trace.p_approve.toFixed(3)}.
            </p>
          </div>
        </div>
      </Section>

      <Section title="Policy constraints and decision">
        {trace.policy ? (
          <>
            <Table
              label="Policy checks"
              rows={trace.policy.checks}
              rowKey={(check) => check.rule}
              columns={[
                { header: "Constraint", cell: (check) => check.constraint },
                { header: "Rule", cell: (check) => check.rule, kind: "code" },
                { header: "Actual value", cell: (check) => check.actual.toFixed(4), kind: "num" },
                { header: "Held", cell: (check) => (check.passed ? "yes" : "no") },
              ]}
            />
            <p className="section__note">
              <strong>Rule applied:</strong> {trace.policy.applied}.
            </p>
            <p className="hint section__note">
              Policy {trace.policy.version}. Every cut-off in force:{" "}
              {Object.entries(trace.policy.thresholds)
                .map(([name, value]) => `${name} = ${value}`)
                .join(", ")}
              .
            </p>
          </>
        ) : (
          <p className="hint">This trace was saved before policy constraints were recorded. Run the case again.</p>
        )}
        <p className="section__note">
          <strong>Post-decision outcome:</strong>{" "}
          {trace.outcome
            ? `${trace.outcome.actual}. The verdict was ${
                trace.outcome.was_correct === null ? "not scored (referred)" : trace.outcome.was_correct ? "right" : "wrong"
              }.`
            : "not recorded yet."}
        </p>
        {trace.outcome && (
          <>
            <p className="section__note">
              <strong>What this outcome taught the system:</strong>{" "}
              {updates.length
                ? `${updates.length} reliability update${updates.length === 1 ? "" : "s"}, ${
                    updates.filter((u) => !u.helped).length
                  } of them lowering trust in a source.`
                : "no reliability update. Either the outcome was not used as feedback (a held-out case), or no field was stated by three documents with a consensus to compare against."}
            </p>
            {updates.length > 0 && (
              <Table
                label="Reliability updates from this outcome"
                rows={updates}
                rowKey={(u, index) => `${u.rule}-${u.claim_id}-${index}`}
                columns={[
                  { header: "Claim", cell: (u) => u.claim_id, kind: "code" },
                  { header: "Source type", cell: (u) => u.source_type, kind: "code" },
                  { header: "Rule", cell: (u) => u.rule },
                  { header: "Trust", cell: (u) => (u.helped ? "up" : "down") },
                  { header: "Why", cell: (u) => u.reason },
                ]}
              />
            )}
          </>
        )}
      </Section>

      <Section title="Sources">
        <Table
          label="Sources"
          rows={trace.sources}
          rowKey={(s) => s.source_id}
          columns={[
            { header: "Source", cell: (s) => s.source_id, kind: "code" },
            { header: "Type", cell: (s) => s.type, kind: "code" },
            { header: "Issued", cell: (s) => s.timestamp, kind: "code" },
            { header: "Reliability of this source type", cell: (s) => s.reliability.toFixed(4), kind: "num" },
            { header: "Stale", cell: (s) => (s.stale ? "yes" : "no") },
            { header: "Read by", cell: (s) => s.extracted_by },
          ]}
        />
        <Fold summary="Source documents (the raw text the claims were read from)">
          {detail.sources.map((source) => (
            <div key={source.source_id}>
              <p className="doc-title">
                {source.source_id} {words(source.type)}, issued {source.timestamp}
              </p>
              <pre className="pre">{source.text}</pre>
            </div>
          ))}
        </Fold>
        <Fold summary="Full decision trace (JSON)">
          <pre className="pre">{JSON.stringify(trace, null, 2)}</pre>
        </Fold>
      </Section>
    </div>
  );
}
