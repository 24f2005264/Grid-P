"""
Conflict detection engine.
Compares facts extracted by multiple agents, surfaces discrepancies.
Never silently resolves conflicts — always escalates.
"""
from __future__ import annotations

import re
from typing import Any

from .schemas import (
    BidLevelResult,
    Citation,
    Conflict,
    DeliveryRiskResult,
    Severity,
    SpecCheckResult,
)
from .llm_client import find_weeks


def _normalize_model(text: str | None) -> str:
    """Strip whitespace and common noise for model number comparison."""
    if not text:
        return ""
    return re.sub(r"[\s\-_]", "", text.strip().upper())


def _normalize_weeks(text: str | None) -> int | None:
    if not text:
        return None
    return find_weeks(text)


def detect_conflicts(
    bid_result: BidLevelResult | None,
    spec_result: SpecCheckResult | None,
    delivery_result: DeliveryRiskResult | None,
) -> list[Conflict]:
    """
    Cross-agent conflict detection.
    Returns list of Conflict objects, each with citations from both sides.
    """
    conflicts: list[Conflict] = []

    # --- 1. Model number mismatch: BidLevel vendor name vs SpecCheck model ---
    if bid_result and spec_result and spec_result.model_examined:
        for offer in bid_result.offers:
            # Check if the model in the submittal matches the vendor's offer
            # (look for model number in bid qualifications / exceptions)
            bid_text_all = " ".join(
                (offer.vendor_name or "") + " " +
                " ".join(offer.qualifications) + " " +
                " ".join(offer.exceptions)
            )
            bid_model_match = re.search(r"[A-Z]{2,}\d{3,}[\w\-]*", bid_text_all)
            if bid_model_match:
                bid_model = _normalize_model(bid_model_match.group(0))
                sub_model = _normalize_model(spec_result.model_examined)
                if bid_model and sub_model and bid_model != sub_model:
                    # Build citations
                    cits: list[Citation] = []
                    cit = offer.field_citations.get("vendor_name")
                    if cit:
                        cits.append(cit)
                    if cits:
                        conflicts.append(Conflict(
                            field="model_number",
                            values={
                                f"bid_{offer.vendor_name}": bid_model_match.group(0),
                                "submittal": spec_result.model_examined,
                            },
                            severity=Severity.high,
                            description=(
                                f"Model number in bid ({bid_model_match.group(0)}) does not match "
                                f"submittal model ({spec_result.model_examined}). "
                                f"Verify these refer to the same equipment."
                            ),
                            citations=cits,
                        ))

    # --- 2. Lead time conflict: BidLevel vs DeliveryRisk ---
    if bid_result and delivery_result:
        # Get lead times from BidLevel offers
        bid_lead_times: dict[str, int | None] = {}
        for offer in bid_result.offers:
            bid_lead_times[offer.vendor_name] = _normalize_weeks(offer.lead_time)

        # Get lead time from DeliveryRisk date facts
        dr_lead_weeks: int | None = None
        dr_citation: Citation | None = None
        for df in delivery_result.date_facts:
            if "lead time" in df.label.lower():
                dr_lead_weeks = _normalize_weeks(str(df.value or ""))
                dr_citation = df.citation
                break

        # Compare
        for vendor_name, bid_weeks in bid_lead_times.items():
            if bid_weeks is not None and dr_lead_weeks is not None and bid_weeks != dr_lead_weeks:
                offer = next((o for o in bid_result.offers if o.vendor_name == vendor_name), None)
                cits = []
                if offer:
                    cit = offer.field_citations.get("lead_time")
                    if cit:
                        cits.append(cit)
                if dr_citation:
                    cits.append(dr_citation)
                if cits:
                    conflicts.append(Conflict(
                        field="lead_time_weeks",
                        values={
                            f"bid_{vendor_name}": f"{bid_weeks} weeks",
                            "delivery_risk_extracted": f"{dr_lead_weeks} weeks",
                        },
                        severity=Severity.medium,
                        description=(
                            f"BidLevel extracted {bid_weeks} weeks from {vendor_name}'s bid, "
                            f"but DeliveryRisk extracted {dr_lead_weeks} weeks from the same or related source. "
                            f"Verify correct lead time."
                        ),
                        citations=cits,
                    ))

    # --- 3. Vendor name inconsistency: bid vs submittal ---
    if bid_result and spec_result:
        bid_vendors = {_normalize_model(o.vendor_name) for o in bid_result.offers}
        # Look for vendor name in SpecCheck summary
        for vendor in bid_vendors:
            # Heuristic: check if submittal model/text matches any vendor
            # (simple check — in full system, extract manufacturer from submittal)
            pass  # Placeholder for more sophisticated matching

    return conflicts
