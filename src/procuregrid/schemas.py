"""
ProcureGrid — Pydantic v2 schemas.
All agent outputs share a common contract; each specialist adds typed extras.
"""
from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AgentStatus(str, enum.Enum):
    ok = "ok"
    partial = "partial"
    failed = "failed"
    skipped = "skipped"


class Severity(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    info = "info"


class SpecStatus(str, enum.Enum):
    compliant = "compliant"
    deviation = "deviation"
    missing = "missing"
    unclear = "unclear"
    not_applicable = "not_applicable"


class RiskLevel(str, enum.Enum):
    low = "low"
    watch = "watch"
    high = "high"
    unknown = "unknown"


class BidCategory(str, enum.Enum):
    lowest_stated_price = "lowest_stated_price"
    most_complete_scope = "most_complete_scope"
    shortest_lead_time = "shortest_lead_time"
    needs_clarification = "needs_clarification"
    not_comparable = "not_comparable"


class PackageResult(str, enum.Enum):
    ready_for_review = "ready_for_review"
    needs_clarification = "needs_clarification"
    blocked = "blocked"


class JobStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


# ---------------------------------------------------------------------------
# Citation
# ---------------------------------------------------------------------------

class Citation(BaseModel):
    source_id: str = Field(..., description="Registered source identifier")
    locator: str = Field(..., description="Page, section, row, cell, paragraph")
    quote: str | None = Field(None, description="Verbatim excerpt ≤30 words")
    citation_valid: bool = True


# ---------------------------------------------------------------------------
# Finding (shared)
# ---------------------------------------------------------------------------

class Finding(BaseModel):
    finding_id: str = Field(default_factory=lambda: str(uuid4())[:8])
    type: str
    claim: str
    severity: Severity
    confidence: float = Field(..., ge=0.0, le=1.0)
    citations: list[Citation] = Field(..., min_length=1,
                                      description="Every finding must cite at least one source")
    assumptions: list[str] = Field(default_factory=list)
    recommended_follow_up: str = ""

    @field_validator("citations")
    @classmethod
    def at_least_one_citation(cls, v: list[Citation]) -> list[Citation]:
        if not v:
            raise ValueError("Every finding must have at least one citation. No citation = invalid finding.")
        return v


# ---------------------------------------------------------------------------
# Common agent output contract
# ---------------------------------------------------------------------------

class AgentOutput(BaseModel):
    agent: str
    agent_version: str = "1.0.0"
    status: AgentStatus
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    requires_human_review: bool = False
    review_reason: str = ""
    source_ids_used: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Source registry
# ---------------------------------------------------------------------------

class SourceType(str, enum.Enum):
    specification = "specification"
    bid = "bid"
    submittal = "submittal"
    po_log = "po_log"
    schedule = "schedule"
    datasheet = "datasheet"
    other = "other"


class SourceRecord(BaseModel):
    source_id: str
    filename: str
    file_hash: str
    source_type: SourceType
    page_count: int | None = None
    extraction_status: str = "pending"
    provenance: str = "synthetic"
    registered_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# BidLevel schemas
# ---------------------------------------------------------------------------

class VendorOffer(BaseModel):
    vendor_name: str
    source_id: str
    base_price: float | None = None
    currency: str | None = None
    freight: float | None = None
    taxes: float | None = None
    commissioning_included: bool | None = None
    startup_support: str | None = None
    warranty: str | None = None
    quote_validity: str | None = None
    lead_time: str | None = None
    payment_terms: str | None = None
    qualifications: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    alternate_offers: list[str] = Field(default_factory=list)
    # Citation per extracted field
    field_citations: dict[str, Citation] = Field(default_factory=dict)


class ScopeItem(BaseModel):
    item: str
    vendor_coverage: dict[str, str | None]  # vendor_name -> "included"/"excluded"/"unclear"/None


class BidLevelResult(AgentOutput):
    agent: Literal["BidLevel"] = "BidLevel"
    offers: list[VendorOffer] = Field(default_factory=list)
    scope_comparison: list[ScopeItem] = Field(default_factory=list)
    categories: dict[str, BidCategory] = Field(
        default_factory=dict,
        description="vendor_name -> BidCategory"
    )
    normalization_notes: list[str] = Field(default_factory=list)
    vendor_questions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# SpecCheck schemas
# ---------------------------------------------------------------------------

class RequirementCheck(BaseModel):
    req_id: str
    requirement: str
    spec_citation: Citation
    submitted_value: str | None = None
    submitted_citation: Citation | None = None
    status: SpecStatus
    notes: str = ""
    confidence: float = Field(..., ge=0.0, le=1.0)


class SpecCheckResult(AgentOutput):
    agent: Literal["SpecCheck"] = "SpecCheck"
    model_examined: str | None = None
    requirements: list[RequirementCheck] = Field(default_factory=list)
    compliant_count: int = 0
    deviation_count: int = 0
    missing_count: int = 0
    unclear_count: int = 0
    reviewer_questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def compute_counts(self) -> "SpecCheckResult":
        self.compliant_count = sum(1 for r in self.requirements if r.status == SpecStatus.compliant)
        self.deviation_count = sum(1 for r in self.requirements if r.status == SpecStatus.deviation)
        self.missing_count = sum(1 for r in self.requirements if r.status == SpecStatus.missing)
        self.unclear_count = sum(1 for r in self.requirements if r.status == SpecStatus.unclear)
        return self


# ---------------------------------------------------------------------------
# DeliveryRisk schemas
# ---------------------------------------------------------------------------

class DateFact(BaseModel):
    label: str
    value: date | str | None
    basis: str = ""
    citation: Citation | None = None


class DeliveryWindow(BaseModel):
    earliest: date | None = None
    latest: date | None = None
    basis: str = ""
    assumptions: list[str] = Field(default_factory=list)


class DeliveryRiskResult(AgentOutput):
    agent: Literal["DeliveryRisk"] = "DeliveryRisk"
    required_on_site: date | None = None
    date_facts: list[DateFact] = Field(default_factory=list)
    delivery_window: DeliveryWindow | None = None
    risk_level: RiskLevel = RiskLevel.unknown
    risk_drivers: list[str] = Field(default_factory=list)
    assessment_type: Literal["rules_based_screening", "statistical_forecast"] = "rules_based_screening"
    mitigation_questions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Conflict detection
# ---------------------------------------------------------------------------

class Conflict(BaseModel):
    conflict_id: str = Field(default_factory=lambda: str(uuid4())[:8])
    field: str
    values: dict[str, Any]  # source_id/agent -> value
    severity: Severity
    description: str
    citations: list[Citation]


# ---------------------------------------------------------------------------
# Package review
# ---------------------------------------------------------------------------

class ProjectInfo(BaseModel):
    name: str
    package: str
    required_on_site_date: date | None = None
    currency: str = "USD"


class ReviewPackageRequest(BaseModel):
    job_id: str = Field(default_factory=lambda: f"pkg_{uuid4().hex[:6]}")
    goal: str
    project: ProjectInfo
    source_ids: list[str]
    requested_agents: list[str] = Field(default_factory=lambda: ["bid_leveler", "spec_checker", "delivery_risk"])
    mode: Literal["read_only"] = "read_only"


class PackageReport(BaseModel):
    job_id: str
    overall_result: PackageResult
    summary: str
    bid_level: BidLevelResult | None = None
    spec_check: SpecCheckResult | None = None
    delivery_risk: DeliveryRiskResult | None = None
    conflicts: list[Conflict] = Field(default_factory=list)
    package_confidence: float
    unresolved_questions: list[str] = Field(default_factory=list)
    requires_human_review: bool = True
    review_reason: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    specialist_versions: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Job state
# ---------------------------------------------------------------------------

class JobRecord(BaseModel):
    job_id: str
    status: JobStatus = JobStatus.pending
    goal: str
    project: ProjectInfo
    source_ids: list[str]
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    error: str | None = None
