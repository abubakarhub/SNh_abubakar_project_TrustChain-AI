// Types and calls for the TrustChain API (trustchain/api.py).
// The shapes mirror the Pydantic models in trustchain/schemas.py.

export type Decision = "approve" | "reject" | "refer";
export type Extractor = "regex" | "llm";
export type OutcomeChoice = "simulated" | "repaid" | "defaulted";

export interface Claim {
  claim_id: string;
  field: string;
  value: number | string;
  source_id: string;
  quote: string;
  quote_verified: boolean;
}

export interface Conflict {
  field: string;
  claim_ids: string[];
  gap_pct: number;
  trusted_claim_id: string;
  resolution: string;
}

export interface Factor {
  name: string;
  value: number | null;
  signal: number;
  weight: number;
  contribution: number;
  based_on: string[];
  note: string;
}

export interface SourceRef {
  source_id: string;
  type: string;
  timestamp: string;
  reliability: number;
  stale: boolean;
  extracted_by: string;
}

export interface PolicyCheck {
  constraint: string;
  rule: string;
  actual: number;
  passed: boolean;
}

export interface PolicyRecord {
  version: string;
  thresholds: Record<string, number>;
  weights: Record<string, number>;
  checks: PolicyCheck[];
  applied: string;
}

export interface ReliabilityUpdate {
  rule: "agreement" | "outcome";
  claim_id: string;
  source_type: string;
  /** True: trust in this source type went up (alpha + 1). False: it went down (beta + 1). */
  helped: boolean;
  reason: string;
}

export interface Outcome {
  actual: string;
  correct_decision: string;
  was_correct: boolean | null;
  recorded_at: string;
  /** Empty for held-out cases: their outcome is shown but never fed the learning. */
  reliability_updates?: ReliabilityUpdate[];
}

export interface Trace {
  trace_id: string;
  case_id: string;
  created_at: string;
  policy_version: string;
  extractor: string;
  sources: SourceRef[];
  claims: Claim[];
  unverified_claim_ids: string[];
  conflicts: Conflict[];
  missing: string[];
  missing_documents: string[];
  factors: Factor[];
  score: number;
  p_approve: number;
  raw_confidence: number;
  calibrated_confidence: number;
  calibration: string;
  policy: PolicyRecord | null;
  decision: Decision;
  explanation: string;
  explanation_by: string;
  outcome: Outcome | null;
}

export interface SourceDocument {
  source_id: string;
  type: string;
  timestamp: string;
  text: string;
}

export interface GraphNode {
  id: string;
  kind: "source" | "claim" | "factor" | "decision";
  label: string;
  sublabel: string;
  detail: string;
  verified: boolean;
}

export interface GraphEdge {
  source: string;
  target: string;
  kind: "supports" | "contradicts" | "derived_from";
}

export interface EvidenceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface CaseDetail {
  case_id: string;
  sources: SourceDocument[];
  trace: Trace | null;
  graph: EvidenceGraph | null;
}

export interface CaseSummary {
  case_id: string;
  documents: string[];
  decision: Decision | null;
  outcome: string | null;
  was_correct: boolean | null;
  /** False for held-out cases: their outcome is shown, but it never fed the learning. */
  outcome_recorded: boolean;
}

export interface ReliabilityRow {
  source_type: string;
  alpha: number;
  beta: number;
  reliability: number;
}

export interface HistoryRow {
  step: number;
  case_id: string;
  source_type: string;
  reliability: number;
}

export interface HeldOutRow {
  case_id: string;
  actual: string;
  before_decision: string;
  before_score: number;
  before_confidence: number;
  after_decision: string;
  after_score: number;
  after_confidence: number;
}

export interface ExperimentSummary {
  generated_at: string;
  seed: number;
  extractor: string;
  rows: { metric: string; before: string; after: string }[];
  outcomes_recorded: number;
  decided: number;
  referred: number;
  held_out_cases: number;
  causes: Record<string, number>;
  held_out: HeldOutRow[];
}

export interface MisleadingClaim {
  rank: number;
  claim_id: string;
  field: string;
  value: number | string;
  source_id: string;
  source_type: string;
  push: number;
  quote: string;
}

export interface ErrorCase {
  case_id: string;
  decision: Decision;
  actual: string;
  cause: string;
  detail: string;
  misleading: MisleadingClaim[];
  pushes: Record<string, number>;
}

export interface Policy {
  approve_at: number;
  reject_at: number;
  min_confidence: number;
  conflict_gap_pct: number;
  max_weight: number;
}

export interface Overview {
  author: string;
  notice: string;
  policy: Policy;
  source_types: string[];
  prior_reliability: number;
  llm: { configured: boolean; model: string };
  default_extractor: Extractor;
  cases: CaseSummary[];
  reliability: ReliabilityRow[];
  history: HistoryRow[];
  calibration: string | null;
  experiment: ExperimentSummary | null;
  errors: ErrorCase[];
}

export interface Message {
  message: string;
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Cannot reach the server. Check that it is running.");
  }
  if (!response.ok) {
    let detail = `The server answered with an error (${response.status}).`;
    try {
      const payload: unknown = await response.json();
      if (payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string") {
        detail = payload.detail;
      }
    } catch {
      // the error had no JSON body; keep the generic message
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const getOverview = () => request<Overview>("/overview");
export const getCase = (caseId: string) => request<CaseDetail>(`/cases/${encodeURIComponent(caseId)}`);
export const runCase = (caseId: string, extractor: Extractor) =>
  request<Message>(`/cases/${encodeURIComponent(caseId)}/run`, { extractor });
export const recordOutcome = (caseId: string, actual: OutcomeChoice, extractor: Extractor) =>
  request<Message>(`/cases/${encodeURIComponent(caseId)}/outcome`, { actual, extractor });
export const runExperiment = (extractor: Extractor) => request<Message>("/experiment", { extractor });
export const resetState = () => request<Message>("/reset", {});
export const traceDownloadUrl = (caseId: string) => `/api/cases/${encodeURIComponent(caseId)}/trace.json`;
