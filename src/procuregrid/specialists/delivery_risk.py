"""
DeliveryRisk Agent — V1: rules-based screening.

Design principles:
- ALL date arithmetic is deterministic Python (never LLM).
- LLM used ONLY for extracting date/duration facts from unstructured text.
- If any input date is missing, delivery window is NOT calculated → unknown risk.
- Output always labeled "rules_based_screening" unless historical data is supplied.
- Never invent dates, approval dates, or probabilities.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from ..evidence import locator_for_match, make_citation, search_content
from ..llm_client import extract_json, find_weeks
from ..schemas import (
    AgentStatus,
    BidLevelResult,
    Citation,
    DateFact,
    DeliveryRiskResult,
    DeliveryWindow,
    Finding,
    RiskLevel,
    Severity,
)
from ..source_registry import get_content

AGENT_VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# Date / duration extractors — deterministic
# ---------------------------------------------------------------------------

DATE_PATTERNS = [
    r"\b(\d{4}-\d{2}-\d{2})\b",           # ISO date
    r"\b(\d{1,2}/\d{1,2}/\d{4})\b",       # M/D/YYYY
    r"\b(\d{1,2}\s+\w+\s+\d{4})\b",       # 15 March 2027
    r"\b(\w+\s+\d{1,2},?\s+\d{4})\b",     # March 15, 2027
]

CONDITIONAL_PATTERNS = [
    r"after approved submittal",
    r"after submittal approval",
    r"after receipt of purchase order",
    r"after PO",
    r"after release",
    r"from date of order",
    r"from receipt of order",
]

SCHEDULE_FLOAT_DAYS = 14  # Assume 2-week float if not stated


def _parse_date(text: str) -> date | None:
    """Try to parse a date string into a Python date."""
    import calendar
    for pat in DATE_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        ds = m.group(1)
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %B %Y", "%B %d %Y",
                    "%B %d, %Y", "%d %b %Y", "%b %d, %Y", "%b %d %Y"):
            try:
                from datetime import datetime
                return datetime.strptime(ds, fmt).date()
            except ValueError:
                continue
    return None


def _extract_lead_time_weeks(text: str) -> tuple[int | None, bool]:
    """
    Returns (weeks, is_conditional).
    is_conditional = True if lead time is "after approved submittal" etc.
    """
    weeks = find_weeks(text)
    is_conditional = any(
        re.search(pat, text, re.IGNORECASE) for pat in CONDITIONAL_PATTERNS
    )
    return weeks, is_conditional


# ---------------------------------------------------------------------------
# LLM fact extraction — extraction only
# ---------------------------------------------------------------------------

def _llm_extract_schedule_facts(source_id: str, content: str) -> dict[str, Any]:
    """
    Use LLM to extract date facts from procurement log / schedule.
    Returns dict of label -> value strings.
    """
    system_prompt = (
        "You are a data extraction assistant for construction schedule documents. "
        "Extract ONLY explicitly stated dates and durations. Never infer or calculate. "
        "Return JSON with any of these keys if found (null if absent): "
        "po_date, submittal_approval_date, required_on_site_date, "
        "quoted_lead_time, lead_time_basis, schedule_float_days, milestones. "
        "Values must be verbatim from the document."
    )
    result, meta = extract_json(system_prompt, content[:4000])
    result["_llm_meta"] = meta
    return result


# ---------------------------------------------------------------------------
# Risk calculation — DETERMINISTIC
# ---------------------------------------------------------------------------

def _calculate_risk(
    required_on_site: date | None,
    delivery_window: DeliveryWindow | None,
    lead_time_conditional: bool,
    trigger_date_missing: bool,
) -> tuple[RiskLevel, list[str]]:
    """
    Pure deterministic risk classification.
    Returns (risk_level, risk_drivers).
    """
    drivers: list[str] = []

    # Rule 1: Conditional lead time + missing trigger date → unknown
    if lead_time_conditional and trigger_date_missing:
        drivers.append("Lead time is conditional (e.g., 'after approved submittal') but trigger date not provided.")
        return RiskLevel.unknown, drivers

    # Rule 2: Can't calculate without required date
    if required_on_site is None:
        drivers.append("Required-on-site date not provided.")
        return RiskLevel.unknown, drivers

    # Rule 3: No delivery window
    if delivery_window is None or delivery_window.earliest is None:
        drivers.append("Delivery window could not be calculated from available data.")
        return RiskLevel.unknown, drivers

    # Rule 4: Date arithmetic
    days_until_required = (required_on_site - date.today()).days
    earliest_arrival = delivery_window.earliest
    days_until_arrival = (earliest_arrival - date.today()).days

    gap = days_until_required - days_until_arrival  # positive = buffer

    if gap < 0:
        drivers.append(
            f"Earliest estimated delivery ({earliest_arrival}) is AFTER required-on-site date ({required_on_site}). "
            f"Gap: {abs(gap)} days late."
        )
        return RiskLevel.high, drivers

    if gap < SCHEDULE_FLOAT_DAYS:
        drivers.append(
            f"Delivery buffer is {gap} days, below {SCHEDULE_FLOAT_DAYS}-day threshold. "
            f"Schedule is tight; any delay creates a critical path impact."
        )
        return RiskLevel.watch, drivers

    drivers.append(f"Estimated delivery buffer: {gap} days before required-on-site date.")
    return RiskLevel.low, drivers


# ---------------------------------------------------------------------------
# Main agent entrypoint
# ---------------------------------------------------------------------------

def run_delivery_risk(
    required_on_site_date: date | None,
    bid_source_ids: list[str],
    po_log_source_ids: list[str],
    schedule_source_ids: list[str],
    bid_level_result: "BidLevelResult | None" = None,
) -> DeliveryRiskResult:
    """
    Run DeliveryRisk analysis. All inputs must be source_ids.
    If bid_level_result is provided, its already-parsed lead-time facts are used
    instead of re-extracting from bid documents (improves accuracy and speed).
    """
    all_source_ids = bid_source_ids + po_log_source_ids + schedule_source_ids
    date_facts: list[DateFact] = []
    findings: list[Finding] = []
    missing_info: list[str] = []
    mitigation_questions: list[str] = []

    # --- Extract date facts from all sources ---
    lead_time_weeks: int | None = None
    lead_time_conditional = False
    lead_time_citation: Citation | None = None
    po_date: date | None = None
    submittal_approval_date: date | None = None

    # Seed lead-time from BidLevel output when available (avoids double-parsing)
    if bid_level_result is not None:
        for finding in bid_level_result.findings:
            if finding.type == "lead_time_risk" and finding.citations:
                # Extract weeks from the finding claim, e.g. "has the longest quoted lead time (36 weeks)"
                m = re.search(r"(\d+)\s*weeks?", finding.claim)
                if m and lead_time_weeks is None:
                    lead_time_weeks = int(m.group(1))
                    lead_time_citation = finding.citations[0]
            elif finding.type == "conditional_lead_time" and finding.citations:
                lead_time_conditional = True
                m = re.search(r"(\d+)\s*weeks?", finding.claim)
                if m and lead_time_weeks is None:
                    lead_time_weeks = int(m.group(1))
                    lead_time_citation = finding.citations[0]
        # Also harvest from vendor_questions and facts lists on the bid result
        if hasattr(bid_level_result, "facts"):
            for fact in (bid_level_result.facts or []):
                if hasattr(fact, "fact_type") and "lead_time" in str(fact.fact_type):
                    if hasattr(fact, "numeric_value") and fact.numeric_value and lead_time_weeks is None:
                        lead_time_weeks = int(fact.numeric_value)

    # From bid documents (re-parse only if BidLevel didn't supply lead time)
    for sid in bid_source_ids:
        content = get_content(sid)
        if not content:
            missing_info.append(f"Bid source '{sid}' not available.")
            continue

        weeks, conditional = _extract_lead_time_weeks(content)
        if weeks is not None and lead_time_weeks is None:
            lead_time_weeks = weeks
            lead_time_conditional = conditional
            lt_match = re.search(r".{0,100}" + str(weeks) + r"\s*weeks?.{0,100}", content, re.IGNORECASE | re.DOTALL)
            lt_text = lt_match.group(0).strip()[:80] if lt_match else f"{weeks} weeks"
            loc = locator_for_match(sid, str(weeks))
            try:
                lead_time_citation = make_citation(sid, loc, lt_text)
            except Exception:
                pass

            basis = "conditional — after approved submittal" if conditional else "from PO/order date"
            date_facts.append(DateFact(
                label=f"Quoted lead time ({sid})",
                value=f"{weeks} weeks",
                basis=basis,
                citation=lead_time_citation,
            ))

    # From PO log
    for sid in po_log_source_ids:
        content = get_content(sid)
        if not content:
            missing_info.append(f"PO log source '{sid}' not available.")
            continue

        llm_facts = _llm_extract_schedule_facts(sid, content)
        llm_facts.pop("_llm_meta", None)

        # PO date
        po_str = llm_facts.get("po_date") or ""
        if po_str:
            po_date = _parse_date(str(po_str))
            if po_date:
                try:
                    loc = locator_for_match(sid, str(po_str))
                    cit = make_citation(sid, loc, str(po_str)[:40])
                except Exception:
                    cit = None
                date_facts.append(DateFact(label="PO Date", value=po_date, basis="Explicit in PO log", citation=cit))

        # Submittal approval date
        sa_str = llm_facts.get("submittal_approval_date") or ""
        if sa_str:
            submittal_approval_date = _parse_date(str(sa_str))
            if submittal_approval_date:
                try:
                    loc = locator_for_match(sid, str(sa_str))
                    cit = make_citation(sid, loc, str(sa_str)[:40])
                except Exception:
                    cit = None
                date_facts.append(DateFact(
                    label="Submittal Approval Date", value=submittal_approval_date,
                    basis="Explicit in PO log", citation=cit
                ))

    # From schedule
    for sid in schedule_source_ids:
        content = get_content(sid)
        if not content:
            missing_info.append(f"Schedule source '{sid}' not available.")
            continue

        llm_facts = _llm_extract_schedule_facts(sid, content)
        llm_facts.pop("_llm_meta", None)

        # Required date from schedule (may override input)
        ros_str = llm_facts.get("required_on_site_date") or ""
        if ros_str and not required_on_site_date:
            required_on_site_date = _parse_date(str(ros_str))

        milestones = llm_facts.get("milestones") or []
        if milestones:
            for ms in (milestones if isinstance(milestones, list) else []):
                date_facts.append(DateFact(label=f"Milestone: {ms}", value=None, basis="Schedule document"))

    # Record required date
    if required_on_site_date:
        date_facts.append(DateFact(
            label="Required On-Site Date",
            value=required_on_site_date,
            basis="Project requirement",
        ))
    else:
        missing_info.append("Required-on-site date not provided.")
        mitigation_questions.append("What is the required-on-site date for this equipment?")

    # --- Delivery window calculation --- DETERMINISTIC ONLY ---
    delivery_window: DeliveryWindow | None = None
    trigger_date_missing = False

    if lead_time_weeks is not None:
        if lead_time_conditional:
            # Trigger event: submittal approval
            if submittal_approval_date:
                start = submittal_approval_date
                earliest = start + timedelta(weeks=lead_time_weeks)
                latest = earliest + timedelta(weeks=2)  # 2-week buffer
                delivery_window = DeliveryWindow(
                    earliest=earliest,
                    latest=latest,
                    basis=f"{lead_time_weeks} weeks after submittal approval ({submittal_approval_date})",
                    assumptions=["Lead time starts at submittal approval date as stated in bid."],
                )
            else:
                trigger_date_missing = True
                missing_info.append(
                    "Lead time is conditional on submittal approval date, which is not provided. "
                    "Delivery window cannot be calculated."
                )
                mitigation_questions.append(
                    "What is the submittal approval date? Lead time cannot start until this is known."
                )
        elif po_date:
            start = po_date
            earliest = start + timedelta(weeks=lead_time_weeks)
            latest = earliest + timedelta(weeks=2)
            delivery_window = DeliveryWindow(
                earliest=earliest,
                latest=latest,
                basis=f"{lead_time_weeks} weeks from PO date ({po_date})",
                assumptions=["Lead time starts at PO date."],
            )
        else:
            trigger_date_missing = True
            missing_info.append(
                "Lead time found but no trigger date (PO date or submittal approval date). "
                "Cannot calculate delivery window."
            )
            mitigation_questions.append(
                "What is the PO date or expected order date? Needed to calculate delivery window."
            )
    else:
        missing_info.append("No lead time found in bid documents.")
        mitigation_questions.append("Request quoted lead time from vendor(s).")

    # --- Risk classification — DETERMINISTIC ---
    risk_level, risk_drivers = _calculate_risk(
        required_on_site=required_on_site_date,
        delivery_window=delivery_window,
        lead_time_conditional=lead_time_conditional,
        trigger_date_missing=trigger_date_missing,
    )

    # Generate findings
    if risk_level == RiskLevel.unknown and trigger_date_missing:
        # Citation: use the bid source that had the conditional lead time
        if lead_time_citation:
            findings.append(Finding(
                finding_id="dr_unknown_trigger",
                type="missing_prerequisite",
                claim=(
                    f"Lead time is conditional (e.g., 'after approved submittal') but the "
                    f"trigger date is not provided. Delivery window cannot be calculated. "
                    f"Risk classified as UNKNOWN."
                ),
                severity=Severity.high,
                confidence=1.0,
                citations=[lead_time_citation],
                recommended_follow_up="Obtain submittal approval date to enable delivery window calculation.",
            ))

    if risk_level == RiskLevel.high and delivery_window and required_on_site_date:
        cits = [c.citation for c in date_facts if c.citation and c.label == "Required On-Site Date"]
        if lead_time_citation:
            cits = [lead_time_citation]
        if cits:
            findings.append(Finding(
                finding_id="dr_high_risk_late",
                type="schedule_risk",
                claim=(
                    f"Estimated earliest delivery ({delivery_window.earliest}) is after required-on-site "
                    f"date ({required_on_site_date}). High schedule risk."
                ),
                severity=Severity.critical,
                confidence=0.9,
                citations=cits,
                recommended_follow_up="Expedite order and confirm lead time with vendor; notify project scheduler.",
            ))

    if risk_level == RiskLevel.watch:
        if lead_time_citation:
            findings.append(Finding(
                finding_id="dr_watch_tight",
                type="schedule_watch",
                claim=f"Delivery buffer is tight. {risk_drivers[0] if risk_drivers else ''}",
                severity=Severity.medium,
                confidence=0.85,
                citations=[lead_time_citation],
                recommended_follow_up="Monitor submittal approval timeline; set up expedite alerts.",
            ))

    if not risk_level == RiskLevel.unknown and required_on_site_date and not lead_time_weeks:
        # Only add mitigation question finding if we have a source to cite
        if bid_source_ids:
            first_bid_cit = None
            try:
                first_bid_cit = make_citation(bid_source_ids[0], "Full document — lead time not found")
            except Exception:
                pass
            if first_bid_cit:
                findings.append(Finding(
                    finding_id="dr_missing_lead_time",
                    type="missing_data",
                    claim="No quoted lead time found in bid documents. Risk cannot be assessed.",
                    severity=Severity.high,
                    confidence=1.0,
                    citations=[first_bid_cit],
                    recommended_follow_up="Request lead time from all vendors.",
                ))

    # Confidence
    conf = 0.9
    if risk_level == RiskLevel.unknown:
        conf = 0.4
    elif missing_info:
        conf = max(0.5, 0.9 - 0.1 * len(missing_info))

    summary = (
        f"Delivery risk assessment: {risk_level.value.upper()}. "
        + (f"Delivery window: {delivery_window.earliest} – {delivery_window.latest}. " if delivery_window and delivery_window.earliest else "")
        + (f"Required on-site: {required_on_site_date}. " if required_on_site_date else "")
        + f"Assessment type: rules-based screening. "
        + (f"Key issue: {risk_drivers[0]}" if risk_drivers else "")
    )

    return DeliveryRiskResult(
        status=AgentStatus.ok,
        summary=summary,
        findings=findings,
        missing_information=missing_info,
        confidence=conf,
        requires_human_review=risk_level in (RiskLevel.high, RiskLevel.unknown),
        review_reason="Risk level requires human review." if risk_level in (RiskLevel.high, RiskLevel.unknown) else "",
        source_ids_used=all_source_ids,
        required_on_site=required_on_site_date,
        date_facts=date_facts,
        delivery_window=delivery_window,
        risk_level=risk_level,
        risk_drivers=risk_drivers,
        assessment_type="rules_based_screening",
        mitigation_questions=mitigation_questions,
    )
