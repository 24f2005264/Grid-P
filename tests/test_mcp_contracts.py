"""
MCP contract tests — verify tools return valid structured output.
"""
import json
import pytest
from datetime import date
from procuregrid.mcp_server import _dispatch_tool
from procuregrid.state_store import init_db, upsert_job
from procuregrid.data_loader import SYNTHETIC_SOURCES


@pytest.fixture(autouse=True)
def load_demo():
    init_db()
    job_id = "mcp_test_job"
    upsert_job(job_id=job_id, goal="MCP test",
               project={"name": "Project Alpha", "package": "480V Switchgear", "currency": "USD"},
               status="pending",
               source_ids=[s["source_id"] for s in SYNTHETIC_SOURCES])
    _dispatch_tool("load_demo_data", {"job_id": job_id})
    yield


def test_level_bids_returns_valid_json():
    result = _dispatch_tool("level_bids", {"bid_source_ids": ["bid_a", "bid_b", "bid_c"]})
    assert hasattr(result, "agent")
    assert result.agent == "BidLevel"
    assert hasattr(result, "findings")
    assert hasattr(result, "confidence")
    assert 0.0 <= result.confidence <= 1.0


def test_check_submittal_returns_valid_json():
    result = _dispatch_tool("check_submittal", {
        "spec_source_id": "spec_01",
        "submittal_source_ids": ["submittal_a"],
    })
    assert result.agent == "SpecCheck"
    assert hasattr(result, "requirements")
    assert len(result.requirements) > 0


def test_assess_delivery_risk_returns_valid_json():
    result = _dispatch_tool("assess_delivery_risk", {
        "required_on_site_date": "2027-03-15",
        "bid_source_ids": ["bid_c"],
        "po_log_source_ids": ["po_log"],
        "schedule_source_ids": ["schedule_01"],
    })
    assert result.agent == "DeliveryRisk"
    assert result.assessment_type == "rules_based_screening"
    assert result.risk_level.value in ("low", "watch", "high", "unknown")


def test_review_package_returns_structured_report():
    result = _dispatch_tool("review_package", {
        "job_id": "mcp_full_test",
        "goal": "Full package review for Project Alpha switchgear",
        "project_name": "Project Alpha",
        "package_name": "480V Switchgear",
        "required_on_site_date": "2027-03-15",
        "source_ids": ["spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"],
    })
    assert hasattr(result, "job_id")
    assert hasattr(result, "overall_result")
    assert hasattr(result, "package_confidence")
    assert 0.0 <= result.package_confidence <= 1.0
    assert result.requires_human_review is True  # Always true in MVP


def test_all_findings_serializable():
    """All findings must be serializable to JSON (MCP requires this)."""
    result = _dispatch_tool("review_package", {
        "job_id": "mcp_serial_test",
        "goal": "Serialization test",
        "source_ids": ["bid_a", "spec_01", "submittal_a"],
    })
    # Should not raise
    serialized = json.dumps(result.model_dump(mode="json"), default=str)
    parsed = json.loads(serialized)
    assert "overall_result" in parsed


def test_unknown_tool_raises():
    with pytest.raises(ValueError, match="Unknown tool"):
        _dispatch_tool("nonexistent_tool_xyz", {})


def test_get_job_status():
    _dispatch_tool("load_demo_data", {"job_id": "status_test_job"})
    result = _dispatch_tool("get_job_status", {"job_id": "status_test_job"})
    assert "job_id" in result or "status" in result
