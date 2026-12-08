"""
Workflow runner — orchestration only.
Responsibilities:
  - Register sources
  - Route sources to specialists
  - Run specialists (parallel where possible)
  - Validate outputs
  - Detect conflicts
  - Compose final package report
  - Persist job state and audit events

Does NOT perform specialist analysis.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
from datetime import date
from typing import Any

from .conflict_detector import detect_conflicts
from .schemas import (
    AgentStatus,
    BidLevelResult,
    Conflict,
    DeliveryRiskResult,
    JobRecord,
    JobStatus,
    PackageReport,
    PackageResult,
    ProjectInfo,
    ReviewPackageRequest,
    SourceType,
    SpecCheckResult,
)
from .source_registry import get_content, load_project_alpha_sources, register_text_source
from .specialists.bid_leveler import run_bid_level
from .specialists.delivery_risk import run_delivery_risk
from .specialists.spec_checker import run_spec_check
from .state_store import (
    get_job,
    get_step,
    init_db,
    log_event,
    save_finding,
    upsert_job,
    upsert_step,
)
from .validator import validate_agent_output

WORKFLOW_VERSION = "1.0.0"

# Source type routing
SOURCE_ROUTING = {
    SourceType.bid: ["bid_leveler", "delivery_risk"],
    SourceType.specification: ["spec_checker"],
    SourceType.submittal: ["spec_checker"],
    SourceType.po_log: ["delivery_risk"],
    SourceType.schedule: ["delivery_risk"],
    SourceType.datasheet: ["spec_checker"],
}


def _route_sources(source_records: list[dict]) -> dict[str, list[str]]:
    """Route source_ids to specialists based on source type."""
    routing: dict[str, list[str]] = {
        "bid_leveler": [],
        "spec_checker": [],
        "delivery_risk": [],
    }
    for rec in source_records:
        try:
            stype = SourceType(rec["source_type"])
        except ValueError:
            continue
        for specialist in SOURCE_ROUTING.get(stype, []):
            routing[specialist].append(rec["source_id"])
    return routing


def _persist_findings(job_id: str, specialist: str, result: Any) -> None:
    """Persist findings from an agent result to the DB."""
    if not hasattr(result, "findings"):
        return
    for f in result.findings:
        save_finding(
            job_id=job_id,
            finding_id=f.finding_id,
            specialist=specialist,
            claim=f.claim,
            severity=f.severity.value,
            confidence=f.confidence,
            citations=[c.model_dump() for c in f.citations],
            review_flag=result.requires_human_review,
        )


def _compute_package_confidence(
    bid: BidLevelResult | None,
    spec: SpecCheckResult | None,
    delivery: DeliveryRiskResult | None,
) -> float:
    """
    Package confidence cannot exceed weakest critical dependency.
    """
    confs = []
    if bid:
        confs.append(bid.confidence)
    if spec:
        confs.append(spec.confidence)
    if delivery:
        confs.append(delivery.confidence)
    return min(confs) if confs else 0.0


def _determine_package_result(
    bid: BidLevelResult | None,
    spec: SpecCheckResult | None,
    delivery: DeliveryRiskResult | None,
    conflicts: list[Conflict],
) -> PackageResult:
    """Deterministic package result classification."""
    if bid is None and spec is None and delivery is None:
        return PackageResult.blocked

    # Any failed specialist → needs_clarification at minimum
    any_failed = any(
        r is not None and r.status == AgentStatus.failed
        for r in [bid, spec, delivery]
    )

    # High-severity conflicts → needs_clarification
    has_conflicts = any(c.severity.value in ("high", "critical") for c in conflicts)

    # Any agent requires human review
    any_review = any(
        r is not None and r.requires_human_review
        for r in [bid, spec, delivery]
    )

    if any_failed or has_conflicts or any_review:
        return PackageResult.needs_clarification

    return PackageResult.ready_for_review


def run_package_review(request: ReviewPackageRequest) -> PackageReport:
    """
    Main workflow entrypoint.
    Synchronous implementation; suitable for MVP.
    """
    init_db()
    job_id = request.job_id
    log_event(job_id, "workflow_started", {"job_id": job_id, "goal": request.goal})

    # Persist job
    upsert_job(
        job_id=job_id,
        goal=request.goal,
        project=request.project.model_dump(mode="json"),
        status=JobStatus.running.value,
        source_ids=request.source_ids,
    )

    # --- Source registration ---
    # For MVP: load synthetic sources if requested source_ids match project_alpha
    source_records: list[dict] = []
    for sid in request.source_ids:
        if get_content(sid) is None:
            # Try to load from project alpha synthetic data
            pass  # Will be populated by API layer

    # Gather registered sources
    from .state_store import list_sources_for_job
    source_records = list_sources_for_job(job_id)

    # If no sources registered yet, try loading project alpha
    if not source_records:
        recs = load_project_alpha_sources(job_id)
        source_records = [r.model_dump(mode="json") for r in recs]
        log_event(job_id, "sources_loaded", {"count": len(source_records)})

    # Route sources
    routing = _route_sources(source_records)
    log_event(job_id, "sources_routed", routing)

    required_agents = set(request.requested_agents)

    # --- Run specialists (sequential in V1; easy to parallelize) ---
    bid_result: BidLevelResult | None = None
    spec_result: SpecCheckResult | None = None
    delivery_result: DeliveryRiskResult | None = None

    # BidLevel
    if "bid_leveler" in required_agents and routing["bid_leveler"]:
        step_id = f"{job_id}_bid"
        upsert_step(step_id, job_id, "bid_leveler", "running")
        log_event(job_id, "specialist_started", {"specialist": "BidLevel"})
        try:
            bid_result = run_bid_level(
                bid_source_ids=routing["bid_leveler"],
            )
            errors = validate_agent_output(bid_result)
            if errors:
                log_event(job_id, "validation_warnings", {"agent": "BidLevel", "errors": errors})
            upsert_step(step_id, job_id, "bid_leveler", "completed",
                        output_json=bid_result.model_dump_json())
            _persist_findings(job_id, "BidLevel", bid_result)
            log_event(job_id, "specialist_completed", {"specialist": "BidLevel",
                                                        "findings": len(bid_result.findings)})
        except Exception as exc:
            upsert_step(step_id, job_id, "bid_leveler", "failed")
            log_event(job_id, "specialist_failed", {"specialist": "BidLevel", "error": str(exc)})

    # SpecCheck
    if "spec_checker" in required_agents and routing["spec_checker"]:
        step_id = f"{job_id}_spec"
        upsert_step(step_id, job_id, "spec_checker", "running")
        log_event(job_id, "specialist_started", {"specialist": "SpecCheck"})
        spec_sources = routing["spec_checker"]
        spec_sid = next((s for s in spec_sources
                         if "spec" in s.lower()), spec_sources[0] if spec_sources else None)
        submittal_sids = [s for s in spec_sources if s != spec_sid]
        try:
            spec_result = run_spec_check(
                spec_source_id=spec_sid,
                submittal_source_ids=submittal_sids,
            )
            errors = validate_agent_output(spec_result)
            if errors:
                log_event(job_id, "validation_warnings", {"agent": "SpecCheck", "errors": errors})
            upsert_step(step_id, job_id, "spec_checker", "completed",
                        output_json=spec_result.model_dump_json())
            _persist_findings(job_id, "SpecCheck", spec_result)
            log_event(job_id, "specialist_completed", {"specialist": "SpecCheck",
                                                        "findings": len(spec_result.findings)})
        except Exception as exc:
            upsert_step(step_id, job_id, "spec_checker", "failed")
            log_event(job_id, "specialist_failed", {"specialist": "SpecCheck", "error": str(exc)})

    # DeliveryRisk
    if "delivery_risk" in required_agents:
        step_id = f"{job_id}_dr"
        upsert_step(step_id, job_id, "delivery_risk", "running")
        log_event(job_id, "specialist_started", {"specialist": "DeliveryRisk"})
        try:
            delivery_result = run_delivery_risk(
                required_on_site_date=request.project.required_on_site_date,
                bid_source_ids=routing["bid_leveler"],
                po_log_source_ids=routing["delivery_risk"],
                schedule_source_ids=routing["delivery_risk"],
                bid_level_result=bid_result,  # pass already-parsed lead-time facts
            )
            errors = validate_agent_output(delivery_result)
            if errors:
                log_event(job_id, "validation_warnings", {"agent": "DeliveryRisk", "errors": errors})
            upsert_step(step_id, job_id, "delivery_risk", "completed",
                        output_json=delivery_result.model_dump_json())
            _persist_findings(job_id, "DeliveryRisk", delivery_result)
            log_event(job_id, "specialist_completed", {"specialist": "DeliveryRisk",
                                                        "findings": len(delivery_result.findings)})
        except Exception as exc:
            upsert_step(step_id, job_id, "delivery_risk", "failed")
            log_event(job_id, "specialist_failed", {"specialist": "DeliveryRisk", "error": str(exc)})

    # --- Cross-agent conflict detection ---
    conflicts = detect_conflicts(bid_result, spec_result, delivery_result)
    if conflicts:
        log_event(job_id, "conflicts_detected", {"count": len(conflicts),
                                                   "fields": [c.field for c in conflicts]})

    # --- Package report ---
    pkg_confidence = _compute_package_confidence(bid_result, spec_result, delivery_result)
    overall_result = _determine_package_result(bid_result, spec_result, delivery_result, conflicts)

    unresolved: list[str] = []
    if bid_result:
        unresolved.extend(bid_result.vendor_questions)
    if spec_result:
        unresolved.extend(spec_result.reviewer_questions)
    if delivery_result:
        unresolved.extend(delivery_result.mitigation_questions)
    for c in conflicts:
        unresolved.append(f"CONFLICT [{c.field}]: {c.description}")

    # De-duplicate
    seen_q = set()
    unique_q = []
    for q in unresolved:
        if q not in seen_q:
            seen_q.add(q)
            unique_q.append(q)

    needs_review = overall_result != PackageResult.ready_for_review
    review_reason = ""
    if conflicts:
        review_reason += f"{len(conflicts)} cross-agent conflict(s) detected. "
    if bid_result and bid_result.requires_human_review:
        review_reason += "BidLevel flagged issues. "
    if spec_result and spec_result.requires_human_review:
        review_reason += "SpecCheck found deviations/missing evidence. "
    if delivery_result and delivery_result.requires_human_review:
        review_reason += "DeliveryRisk requires attention. "

    summary_parts = [
        f"Package review for {request.project.name} — {request.project.package}.",
        f"Overall result: {overall_result.value}.",
        f"Package confidence: {pkg_confidence:.0%}.",
    ]
    if bid_result:
        summary_parts.append(f"BidLevel: {len(bid_result.offers)} offer(s) analyzed, "
                              f"{len(bid_result.findings)} finding(s).")
    if spec_result:
        summary_parts.append(f"SpecCheck: {len(spec_result.requirements)} requirement(s) checked "
                              f"({spec_result.compliant_count} compliant, "
                              f"{spec_result.deviation_count} deviation, "
                              f"{spec_result.missing_count} missing).")
    if delivery_result:
        summary_parts.append(f"DeliveryRisk: {delivery_result.risk_level.value.upper()}.")
    if conflicts:
        summary_parts.append(f"{len(conflicts)} cross-agent conflict(s) require resolution.")

    report = PackageReport(
        job_id=job_id,
        overall_result=overall_result,
        summary=" ".join(summary_parts),
        bid_level=bid_result,
        spec_check=spec_result,
        delivery_risk=delivery_result,
        conflicts=conflicts,
        package_confidence=pkg_confidence,
        unresolved_questions=unique_q,
        requires_human_review=needs_review,
        review_reason=review_reason.strip(),
        specialist_versions={
            "BidLevel": "1.0.0",
            "SpecCheck": "1.0.0",
            "DeliveryRisk": "1.0.0",
            "WorkflowRunner": WORKFLOW_VERSION,
        },
    )

    upsert_job(job_id=job_id, goal=request.goal,
               project=request.project.model_dump(mode="json"),
               status=JobStatus.completed.value,
               source_ids=request.source_ids)
    log_event(job_id, "workflow_completed", {
        "overall_result": overall_result.value,
        "confidence": pkg_confidence,
        "conflicts": len(conflicts),
    })

    return report
