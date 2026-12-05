"""
Validation layer.
Schema validation is enforced by Pydantic. This module adds:
  - Citation validity checks
  - Confidence range sanity
  - Required field completeness
  - Status enum correctness
  - Source ID existence checks
"""
from __future__ import annotations

from .evidence import validate_citation
from .schemas import AgentOutput, BidLevelResult, DeliveryRiskResult, SpecCheckResult


def validate_agent_output(result: AgentOutput) -> list[str]:
    """
    Validate a completed agent output.
    Returns list of error/warning strings. Empty = OK.
    """
    errors: list[str] = []

    # Confidence bounds
    if not (0.0 <= result.confidence <= 1.0):
        errors.append(f"[{result.agent}] confidence {result.confidence} out of [0,1]")

    # Every finding must have at least one citation
    for finding in result.findings:
        if not finding.citations:
            errors.append(
                f"[{result.agent}] Finding '{finding.finding_id}' has no citations — invalid."
            )

        # Validate each citation
        for cit in finding.citations:
            valid, reason = validate_citation(cit)
            if not valid:
                errors.append(
                    f"[{result.agent}] Finding '{finding.finding_id}' citation to "
                    f"'{cit.source_id}': {reason}"
                )

        # Confidence per finding
        if not (0.0 <= finding.confidence <= 1.0):
            errors.append(
                f"[{result.agent}] Finding '{finding.finding_id}' confidence out of range."
            )

    # Agent-specific checks
    if isinstance(result, BidLevelResult):
        for offer in result.offers:
            if not offer.field_citations:
                errors.append(
                    f"[BidLevel] Offer '{offer.vendor_name}' has no field citations."
                )

    if isinstance(result, SpecCheckResult):
        for req in result.requirements:
            # Missing evidence should never produce a 'compliant' result
            from .schemas import SpecStatus
            if req.status == SpecStatus.compliant and req.submitted_citation is None:
                errors.append(
                    f"[SpecCheck] {req.req_id} marked compliant but has no submitted citation."
                )
            if req.status == SpecStatus.missing and req.submitted_value is not None:
                errors.append(
                    f"[SpecCheck] {req.req_id} marked missing but has submitted_value."
                )

    if isinstance(result, DeliveryRiskResult):
        from .schemas import RiskLevel
        # If window exists, neither date should be None
        if result.delivery_window:
            if result.delivery_window.earliest is None and result.risk_level != RiskLevel.unknown:
                errors.append(
                    "[DeliveryRisk] delivery_window.earliest is None but risk_level is not unknown."
                )

    return errors
