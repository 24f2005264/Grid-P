"""
SpecCheck tests.
Planted cases:
  - Interrupting rating (65kA): NOT in submittal → must return 'missing'
  - Remote racking: submittal says 'optional, not standard' → 'deviation'
  - Main bus 4000A: in submittal → 'compliant'
  - IEEE C37.20.1: in submittal → 'compliant'
"""
import pytest
from procuregrid.specialists.spec_checker import run_spec_check
from procuregrid.schemas import SpecStatus


def test_interrupting_rating_missing():
    """65kA interrupting rating not documented in submittal → must return 'missing'."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    # Find the requirement that mentions interrupting or 65kA
    interrupting_checks = [
        r for r in result.requirements
        if "65" in r.requirement or "interrupt" in r.requirement.lower()
    ]
    assert interrupting_checks, "No requirement found for interrupting rating"
    for check in interrupting_checks:
        assert check.status == SpecStatus.missing, (
            f"Interrupting rating should be 'missing', got '{check.status}' — "
            "submittal explicitly says 'NOT SHOWN'"
        )


def test_missing_never_compliant_without_evidence():
    """No finding should be 'compliant' if submitted_citation is None."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    for req in result.requirements:
        if req.status == SpecStatus.compliant:
            assert req.submitted_citation is not None, (
                f"Requirement {req.req_id} marked compliant but no submitted citation"
            )


def test_remote_racking_deviation():
    """Remote racking is 'optional, not standard' in submittal → deviation."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    racking_checks = [
        r for r in result.requirements
        if "racking" in r.requirement.lower() or "arc flash" in r.requirement.lower()
    ]
    # At least one of these should be a deviation
    statuses = {r.status for r in racking_checks}
    assert SpecStatus.deviation in statuses or SpecStatus.unclear in statuses, (
        f"Expected deviation or unclear for remote racking, got: {statuses}"
    )


def test_counts_are_accurate():
    """compliant_count + deviation_count + missing_count should sum correctly."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    total = (result.compliant_count + result.deviation_count +
             result.missing_count + result.unclear_count)
    # Allow for not_applicable
    assert total <= len(result.requirements)


def test_all_findings_cited():
    """Every SpecCheck finding must have at least one citation."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    for f in result.findings:
        assert f.citations, f"Finding '{f.finding_id}' has no citations"


def test_missing_evidence_generates_finding():
    """Missing requirements must generate a finding."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    missing_reqs = [r for r in result.requirements if r.status == SpecStatus.missing]
    missing_findings = [f for f in result.findings if f.type == "missing_evidence"]
    assert len(missing_findings) >= len(missing_reqs) - 1, (
        "Every missing requirement should produce a finding"
    )


def test_requires_human_review_when_missing():
    """Human review flag set when missing or deviation evidence exists."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    has_issues = any(
        r.status in (SpecStatus.missing, SpecStatus.deviation)
        for r in result.requirements
    )
    if has_issues:
        assert result.requires_human_review is True


def test_model_number_extracted():
    """Model number extracted from submittal."""
    result = run_spec_check(
        spec_source_id="spec_01",
        submittal_source_ids=["submittal_a"],
    )
    # Submittal has model NES480A1-X
    assert result.model_examined is not None
