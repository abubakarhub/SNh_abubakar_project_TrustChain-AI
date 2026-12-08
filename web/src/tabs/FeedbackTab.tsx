// Feedback: how source reliability moved as outcomes were recorded, and the before/after experiment.
import { useMemo, useState, type PointerEvent } from "react";
import { motion } from "motion/react";

import type { HistoryRow, Overview } from "../api";
import { Empty, Fold, Section, Table } from "../components/bits";
import { CAUSE_WORDS, SERIES_COLORS, words } from "../format";

const W = 820;
const H = 300;
const LEFT = 46;
const RIGHT = 14;
const TOP = 14;
const BOTTOM = 38;

function ReliabilityChart({ history, sourceTypes, prior }: { history: HistoryRow[]; sourceTypes: string[]; prior: number }) {
  // One row per recorded outcome, with step 0 being the starting value of every source type.
  const steps = useMemo(() => {
    const rows = new Map<number, Record<string, number>>();
    rows.set(0, Object.fromEntries(sourceTypes.map((type) => [type, prior])));
    for (const item of history) rows.set(item.step, { ...rows.get(item.step), [item.source_type]: item.reliability });
    return [...rows.entries()].sort((a, b) => a[0] - b[0]).map(([step, values]) => ({ step, values }));
  }, [history, sourceTypes, prior]);
  const [hover, setHover] = useState<number | null>(null);

  const last = steps[steps.length - 1].step;
  const lowest = Math.min(...steps.flatMap((row) => Object.values(row.values)));
  const yMin = Math.min(0.4, Math.floor(lowest * 10) / 10);
  const x = (step: number) => LEFT + (last === 0 ? 0 : (step / last) * (W - LEFT - RIGHT));
  const y = (value: number) => TOP + (1 - (value - yMin) / (1 - yMin)) * (H - TOP - BOTTOM);
  const yTicks: number[] = [];
  for (let tick = Math.round(yMin * 10); tick <= 10; tick += 1) yTicks.push(tick / 10);
  const xTicks = steps.map((row) => row.step).filter((step) => step % 5 === 0);
  const shown = steps[Math.min(hover ?? steps.length - 1, steps.length - 1)];

  function onMove(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    const step = Math.round(((px - LEFT) / (W - LEFT - RIGHT)) * last);
    const nearest = steps.findIndex((row) => row.step >= Math.min(last, Math.max(0, step)));
    setHover(nearest < 0 ? null : nearest);
  }

  return (
    <div className="chart">
      <div className="chart__legend" aria-live="off">
        <span className="hint" style={{ minWidth: "10.5rem" }}>
          {shown.step === 0 ? "Before any outcome" : `After ${shown.step} outcome${shown.step === 1 ? "" : "s"}`}
        </span>
        {sourceTypes.map((type, index) => (
          <span key={type} className="chart__key">
            <span className="chart__dot" style={{ background: SERIES_COLORS[index % SERIES_COLORS.length] }} aria-hidden="true" />
            {words(type)} <span className="mono">{shown.values[type]?.toFixed(3) ?? "n/a"}</span>
          </span>
        ))}
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Line chart of the reliability of each source type after each recorded outcome. The same numbers are in the table below."
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {yTicks.map((tick) => (
          <g key={tick}>
            <line className="chart__grid" x1={LEFT} x2={W - RIGHT} y1={y(tick)} y2={y(tick)} />
            <text className="chart__axis" x={LEFT - 8} y={y(tick) + 4} textAnchor="end">
              {tick.toFixed(1)}
            </text>
          </g>
        ))}
        {xTicks.map((step) => (
          <text key={step} className="chart__axis" x={x(step)} y={H - BOTTOM + 16} textAnchor="middle">
            {step}
          </text>
        ))}
        <text className="chart__axis-title" x={(LEFT + W - RIGHT) / 2} y={H - 4} textAnchor="middle">
          Outcomes recorded
        </text>
        {hover !== null && <line className="chart__cursor" x1={x(shown.step)} x2={x(shown.step)} y1={TOP} y2={H - BOTTOM} />}
        {sourceTypes.map((type, index) => {
          const points = steps.filter((row) => row.values[type] !== undefined);
          const d = points.map((row, i) => `${i === 0 ? "M" : "L"} ${x(row.step).toFixed(1)} ${y(row.values[type]).toFixed(1)}`).join(" ");
          const color = SERIES_COLORS[index % SERIES_COLORS.length];
          return (
            <g key={type}>
              <motion.path
                d={d}
                className="chart__line"
                style={{ stroke: color }}
                initial={{ pathLength: 0 }}
                animate={{ pathLength: 1 }}
                transition={{ duration: 0.7, delay: index * 0.06, ease: [0.23, 1, 0.32, 1] }}
              />
              {hover !== null && shown.values[type] !== undefined && (
                <circle cx={x(shown.step)} cy={y(shown.values[type])} r={4} style={{ fill: color }} />
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export default function FeedbackTab({ overview }: { overview: Overview }) {
  const experiment = overview.experiment;
  const causes = experiment
    ? Object.entries(experiment.causes)
        .map(([cause, count]) => `${CAUSE_WORDS[cause] ?? cause} ${count}`)
        .join(", ") || "none"
    : "";

  return (
    <div>
      <Section title="Source reliability over recorded outcomes">
        {overview.history.length > 0 ? (
          <ReliabilityChart history={overview.history} sourceTypes={overview.source_types} prior={overview.prior_reliability} />
        ) : (
          <Empty
            title="No outcomes recorded yet"
            text="Run a case and record its outcome, or press Run experiment in the left rail. Each recorded outcome adds a point to this chart."
          />
        )}
        <div style={{ marginTop: "0.8rem" }}>
          <Table
            label="Reliability of each source type"
            rows={overview.reliability}
            rowKey={(row) => row.source_type}
            columns={[
              { header: "Source type", cell: (row) => row.source_type, kind: "code" },
              { header: "Alpha: prior 8 + times it agreed", cell: (row) => row.alpha, kind: "num" },
              { header: "Beta: prior 2 + times it was contradicted", cell: (row) => row.beta, kind: "num" },
              { header: "Reliability", cell: (row) => row.reliability.toFixed(3), kind: "num" },
            ]}
          />
        </div>
        <p className="hint section__note">
          Reliability starts at {overview.prior_reliability.toFixed(2)} for every source type. Confidence calibration:{" "}
          {overview.calibration ?? "not fitted yet (needs 10 outcomes)"}.
        </p>
      </Section>

      <Section title="Before and after feedback, on held-out cases">
        {experiment ? (
          <>
            <Table
              label="Before and after feedback"
              rows={experiment.rows}
              rowKey={(row) => row.metric}
              columns={[
                { header: "Metric", cell: (row) => row.metric },
                { header: "Before feedback", cell: (row) => row.before, kind: "num" },
                { header: "After feedback", cell: (row) => row.after, kind: "num" },
              ]}
            />
            <p className="hint section__note">
              From results/metrics.json, generated {experiment.generated_at} (seed {experiment.seed}, extractor{" "}
              {experiment.extractor}). {experiment.outcomes_recorded} cases gave feedback ({experiment.decided} decided,{" "}
              {experiment.referred} referred); the {experiment.held_out_cases} held-out cases never did. Wrong decisions
              and their causes: {causes}.
            </p>
            <Fold summary="Held-out cases one by one">
              <Table
                label="Held-out cases"
                rows={experiment.held_out}
                rowKey={(row) => row.case_id}
                columns={[
                  { header: "Case", cell: (row) => row.case_id, kind: "code" },
                  { header: "Actual outcome", cell: (row) => row.actual },
                  { header: "Before", cell: (row) => row.before_decision },
                  { header: "Before score", cell: (row) => row.before_score.toFixed(2), kind: "num" },
                  { header: "Before confidence", cell: (row) => row.before_confidence.toFixed(2), kind: "num" },
                  { header: "After", cell: (row) => row.after_decision },
                  { header: "After score", cell: (row) => row.after_score.toFixed(2), kind: "num" },
                  { header: "After confidence", cell: (row) => row.after_confidence.toFixed(2), kind: "num" },
                ]}
              />
            </Fold>
          </>
        ) : (
          <Empty title="No experiment results yet" text="Press Run experiment in the left rail. It takes a few seconds." />
        )}
      </Section>
    </div>
  );
}
