"""Pydantic models: the shapes of everything the system reads and writes."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SourceType = Literal["application_form", "credit_report", "bank_statement", "employer_letter"]
FieldName = Literal[
    "monthly_income",
    "monthly_debt_payments",
    "credit_score",
    "employment_months",
    "loan_amount",
    "existing_defaults",
]
DecisionLabel = Literal["approve", "reject", "refer"]
OutcomeLabel = Literal["repaid", "defaulted"]
CauseLabel = Literal[
    "unreliable_source",
    "conflict_resolved_wrongly",
    "missing_information",
    "policy_threshold",
    "policy_weights",
]


# --- inputs ----------------------------------------------------------------
class Source(BaseModel):
    """One document in an applicant file."""

    source_id: str
    case_id: str
    type: SourceType
    timestamp: str  # ISO date the document was issued
    text: str


class CaseFile(BaseModel):
    """What the pipeline is allowed to see: the documents and nothing else."""

    case_id: str
    sources: list[Source]


class GroundTruth(BaseModel):
    """Simulator-only truth. The pipeline never loads this."""

    profile: dict[str, float]  # the six true field values
    p_default: float
    outcome: OutcomeLabel
    planted: dict[str, Any]  # which problems were planted in this case
    stated: dict[str, dict[str, float]]  # source_id -> field -> value written in the document


class Case(CaseFile):
    """A case as saved on disk: the public file plus the hidden ground truth."""

    ground_truth: GroundTruth


# --- evidence --------------------------------------------------------------
class Claim(BaseModel):
    """One fact read from one document, with the exact text it came from."""

    claim_id: str
    field: FieldName
    value: float | str
    source_id: str
    quote: str  # must be an exact substring of the source text
    quote_verified: bool = False


class Conflict(BaseModel):
    """Two or more sources disagree on a field by more than the allowed gap."""

    field: FieldName
    claim_ids: list[str]
    gap_pct: float
    trusted_claim_id: str
    resolution: str  # which claim was trusted and why


class FactorContribution(BaseModel):
    """One line of the score: contribution = weight * signal."""

    name: str
    value: float | None  # human-readable value, e.g. the debt-to-income ratio
    signal: float  # value mapped to [-1, 1]; positive pushes towards approve
    weight: float
    contribution: float
    based_on: list[str]  # claim_ids this factor used
    note: str = ""


class SourceRef(BaseModel):
    """A source as recorded in the trace, with its reliability at decision time."""

    source_id: str
    type: SourceType
    timestamp: str
    reliability: float  # current reliability of this source type
    stale: bool = False
    extracted_by: str = "regex"


class PolicyCheck(BaseModel):
    """One policy constraint, the value it was tested against, and whether it held."""

    constraint: str
    rule: str  # e.g. "p_approve >= 0.65"
    actual: float
    passed: bool


class PolicyRecord(BaseModel):
    """The policy constraints that applied to this decision."""

    version: str
    thresholds: dict[str, float]  # every cut-off the policy uses
    weights: dict[str, float]  # factor weights
    checks: list[PolicyCheck]
    applied: str  # which rule produced the decision, in words


# --- after the outcome is known --------------------------------------------
class ReliabilityUpdate(BaseModel):
    """One change to a source type's reliability, made when this case's outcome was recorded."""

    rule: Literal["agreement", "outcome"]
    claim_id: str
    source_type: SourceType
    helped: bool  # True: alpha + 1 (trust up). False: beta + 1 (trust down)
    reason: str


class Outcome(BaseModel):
    actual: OutcomeLabel
    correct_decision: Literal["approve", "reject"]
    was_correct: bool | None  # None for a referred case
    recorded_at: str
    # Empty for held-out cases: their outcome is shown but never fed the learning.
    reliability_updates: list[ReliabilityUpdate] = Field(default_factory=list)


class MisleadingClaim(BaseModel):
    claim_id: str
    field: FieldName
    source_id: str
    source_type: SourceType
    push: float  # how far this claim moved the score in the wrong direction


class Attribution(BaseModel):
    cause: CauseLabel
    detail: str
    misleading_claims: list[MisleadingClaim]


# --- the product -----------------------------------------------------------
class DecisionTrace(BaseModel):
    """The machine-readable audit trail for one decision."""

    trace_id: str
    case_id: str
    created_at: str
    policy_version: str
    extractor: str
    sources: list[SourceRef]
    claims: list[Claim]
    unverified_claim_ids: list[str] = Field(default_factory=list)
    conflicts: list[Conflict]
    missing: list[str]  # required fields no verified claim covers
    missing_documents: list[str] = Field(default_factory=list)
    factors: list[FactorContribution]
    score: float
    p_approve: float
    raw_confidence: float
    calibrated_confidence: float
    calibration: str  # which calibration was applied
    policy: PolicyRecord | None = None  # the constraints checked to reach the decision
    decision: DecisionLabel
    explanation: str = ""
    explanation_by: str = "template"
    outcome: Outcome | None = None
    attribution: Attribution | None = None


# --- LLM response shapes ---------------------------------------------------
class ExtractedClaim(BaseModel):
    field: str  # unknown field names are dropped by the extractor
    value: float | str
    quote: str


class ExtractionResult(BaseModel):
    claims: list[ExtractedClaim]


class ExplanationResult(BaseModel):
    explanation: str
