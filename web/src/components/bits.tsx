// Small shared pieces: table, meter, section, empty and loading states.
import type { ReactNode } from "react";

import { clamp01 } from "../format";

export interface Column<Row> {
  header: string;
  cell: (row: Row) => ReactNode;
  /** "num" right-aligns in a monospace font, "code" is monospace. */
  kind?: "num" | "code";
}

export function Table<Row>({
  columns,
  rows,
  rowKey,
  label,
}: {
  columns: Column<Row>[];
  rows: Row[];
  rowKey: (row: Row, index: number) => string;
  label: string;
}) {
  return (
    <div className="table-wrap" role="region" aria-label={label} tabIndex={0}>
      <table className="table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.header} scope="col" className={column.kind === "num" ? "num" : undefined}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={rowKey(row, index)}>
              {columns.map((column) => (
                <td key={column.header} className={column.kind}>
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A bar filled to `value` (0-1) with a tick at `tick` (0-1). */
export function Meter({ value, tick, label, low = false }: { value: number; tick: number; label: string; low?: boolean }) {
  return (
    <div className={low ? "meter meter--low" : "meter"} role="img" aria-label={label}>
      <div className="meter__fill" style={{ transform: `scaleX(${clamp01(value).toFixed(4)})` }} />
      <div className="meter__tick" style={{ left: `${(clamp01(tick) * 100).toFixed(1)}%` }} />
    </div>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="section">
      <h2 className="section__title">{title}</h2>
      {children}
    </section>
  );
}

export function Fold({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="fold">
      <summary>{summary}</summary>
      <div className="fold__body">{children}</div>
    </details>
  );
}

export function NotRunYet() {
  return (
    <Empty
      title="This case has not been run yet"
      text="Press Run case above. The engine reads the documents in this file, checks them against each other, and returns a verdict with its full audit trail."
    />
  );
}

export function Empty({ title, text }: { title: string; text: string }) {
  return (
    <div className="empty">
      <h2 className="empty__title">{title}</h2>
      <p className="empty__text">{text}</p>
    </div>
  );
}

export function Skeleton({ height }: { height: number }) {
  return <div className="skeleton" style={{ height }} aria-hidden="true" />;
}

export function Problem({ title, text, onRetry }: { title: string; text: string; onRetry?: () => void }) {
  return (
    <div className="problem" role="alert">
      <h1 className="problem__title">{title}</h1>
      <p>{text}</p>
      {onRetry && (
        <button type="button" className="btn btn--primary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}
