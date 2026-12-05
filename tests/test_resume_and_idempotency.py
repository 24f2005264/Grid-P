"""
Idempotency and resume tests.
Verifies that re-running a job with same inputs produces consistent results.
"""
import pytest
from procuregrid.specialists.bid_leveler import run_bid_level
from procuregrid.specialists.spec_checker import run_spec_check


def test_bid_level_idempotent():
    """Running BidLevel twice on same inputs returns consistent results."""
    result1 = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    result2 = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])

    # Same number of findings
    assert len(result1.findings) == len(result2.findings)
    # Same vendor names
    vendors1 = {o.vendor_name for o in result1.offers}
    vendors2 = {o.vendor_name for o in result2.offers}
    assert vendors1 == vendors2
    # Same categories
    assert result1.categories.keys() == result2.categories.keys()


def test_spec_check_idempotent():
    """Running SpecCheck twice returns consistent requirement counts."""
    result1 = run_spec_check(spec_source_id="spec_01", submittal_source_ids=["submittal_a"])
    result2 = run_spec_check(spec_source_id="spec_01", submittal_source_ids=["submittal_a"])

    assert len(result1.requirements) == len(result2.requirements)
    assert result1.missing_count == result2.missing_count
    assert result1.deviation_count == result2.deviation_count


def test_partial_source_set_produces_partial_result():
    """With only one bid, BidLevel returns partial but valid output."""
    result = run_bid_level(bid_source_ids=["bid_a"])
    assert len(result.offers) == 1
    # No comparison possible with one vendor — but results still valid
    assert result.confidence > 0
    assert result.agent == "BidLevel"


def test_missing_submittal_does_not_crash():
    """SpecCheck with no submittals fails gracefully."""
    result = run_spec_check(spec_source_id="spec_01", submittal_source_ids=[])
    # Should return partial/failed with missing_information, not crash
    assert result.missing_count >= 0  # at least no crash
