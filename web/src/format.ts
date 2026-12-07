// Small display helpers. They only format values; nothing here computes a result.

/** "employer_letter" -> "employer letter" */
export const words = (name: string): string => name.replace(/_/g, " ");

/** 112960 -> "112,960"; text is passed through. */
export const amount = (value: number | string): string =>
  typeof value === "number" ? value.toLocaleString("en-US", { maximumFractionDigits: 0 }) : value;

/** 0.4 -> "+0.40", -2.19 -> "-2.19" */
export const signed = (value: number, digits = 2): string => `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;

/** "confidence is low" -> "Confidence is low" */
export const sentence = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

export const clamp01 = (value: number): number => Math.min(1, Math.max(0, value));

/** "case_0010" -> "Case 0010" */
export const caseTitle = (caseId: string): string => caseId.replace(/^case_/, "Case ");

/** Line colours for the four source types in the chart. Defined per theme in styles.css,
 *  and kept apart from the verdict colours on purpose. */
export const SERIES_COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];

export const VERDICT_WORDS: Record<string, string> = {
  approve: "Approve",
  reject: "Reject",
  refer: "Refer to a human",
};

export const CAUSE_WORDS: Record<string, string> = {
  unreliable_source: "Unreliable source",
  conflict_resolved_wrongly: "Conflict resolved wrongly",
  missing_information: "Missing information",
  policy_threshold: "Policy threshold",
  policy_weights: "Policy weights",
};
