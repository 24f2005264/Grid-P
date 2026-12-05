"""
DeliveryRisk tests.
Key planted cases:
  - Bid C: "32 weeks after approved submittal" + approval date NOT scheduled → UNKNOWN
  - Bid A: "28 weeks from PO" but PO not issued → UNKNOWN (no trigger date)
  - Bid B: "36 weeks from approved submittal" — same issue
  - Schedule has only 7 days float → watch/high risk if delivery possible
"""
import pytest
from datetime import date
from procuregrid.specialists.delivery_risk import run_delivery_risk
from procuregrid.schemas import RiskLevel


def test_conditional_lead_time_no_approval_date_returns_unknown():
    """
    Bid C: 32 weeks after approved submittal.
    PO log shows approval date NOT scheduled.
    Result MUST be UNKNOWN — never invent approval date or calculate delivery.
    """
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=["schedule_01"],
    )
    assert result.risk_level == RiskLevel.unknown, (
        f"Expected UNKNOWN for missing approval date, got {result.risk_level}"
    )
    # Delivery window must NOT be calculated with fake dates
    if result.delivery_window:
        assert result.delivery_window.earliest is None, (
            "No delivery window earliest date should be set when approval date is missing"
        )


def test_no_invented_dates():
    """Agent must not invent approval dates or PO dates."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=[],
    )
    # If risk is unknown, there should be no earliest delivery date
    if result.risk_level == RiskLevel.unknown:
        assert result.delivery_window is None or result.delivery_window.earliest is None


def test_assessment_type_is_rules_based():
    """Assessment type must always be 'rules_based_screening' (V1 never claims statistical)."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_a", "bid_b", "bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=["schedule_01"],
    )
    assert result.assessment_type == "rules_based_screening"


def test_findings_cited_when_risk_unknown():
    """When risk is unknown, finding must cite the conditional lead time source."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=[],
    )
    if result.risk_level == RiskLevel.unknown:
        assert result.findings, "UNKNOWN risk should produce at least one finding"
        for f in result.findings:
            assert f.citations, f"Finding '{f.finding_id}' has no citations"


def test_missing_required_date_returns_unknown():
    """Without required-on-site date, risk must be UNKNOWN."""
    result = run_delivery_risk(
        required_on_site_date=None,  # deliberately omitted
        bid_source_ids=["bid_a"],
        po_log_source_ids=[],
        schedule_source_ids=[],
    )
    assert result.risk_level == RiskLevel.unknown
    assert any("required" in m.lower() or "on-site date" in m.lower()
               for m in result.missing_information)


def test_lead_time_extracted_from_bid_a():
    """Bid A states '28 weeks from receipt of purchase order' — should be extracted."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_a"],
        po_log_source_ids=[],
        schedule_source_ids=[],
    )
    lead_facts = [df for df in result.date_facts if "lead time" in df.label.lower()]
    assert lead_facts, "Lead time fact not extracted from Bid A"
    assert any("28" in str(df.value) for df in lead_facts), (
        "Expected 28 weeks from Bid A"
    )


def test_human_review_required_for_unknown_or_high():
    """Human review flag set for UNKNOWN and HIGH risk."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=[],
    )
    if result.risk_level in (RiskLevel.unknown, RiskLevel.high):
        assert result.requires_human_review is True


def test_mitigation_questions_present_for_unknown():
    """When risk is unknown, agent must provide mitigation questions."""
    result = run_delivery_risk(
        required_on_site_date=date(2027, 3, 15),
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=[],
    )
    if result.risk_level == RiskLevel.unknown:
        assert result.mitigation_questions, "No mitigation questions for UNKNOWN risk"
