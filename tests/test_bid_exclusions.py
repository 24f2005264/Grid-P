"""
BidLevel exclusion detection tests.
Planted cases:
  - Bid A: excludes commissioning AND freight
  - Bid B: most complete scope
  - Bid C: conditional lead time
"""
import pytest
from procuregrid.specialists.bid_leveler import run_bid_level
from procuregrid.schemas import BidCategory, Severity


def test_bid_a_excludes_commissioning():
    """Bid A explicitly excludes commissioning — must be detected."""
    result = run_bid_level(bid_source_ids=["bid_a"])
    offer = next(o for o in result.offers if "Northstar" in o.vendor_name)
    assert offer.commissioning_included is False, "Bid A commissioning should be False"
    # Finding must be raised
    commission_findings = [f for f in result.findings if "commissioning" in f.claim.lower()]
    assert commission_findings, "No commissioning exclusion finding for Bid A"
    assert all(f.citations for f in commission_findings), "Commission finding has no citation"


def test_bid_a_excludes_freight():
    """Bid A explicitly excludes freight — must be detected."""
    result = run_bid_level(bid_source_ids=["bid_a"])
    freight_findings = [f for f in result.findings if "freight" in f.claim.lower()]
    assert freight_findings, "No freight exclusion finding for Bid A"


def test_bid_a_not_declared_cheapest_comparable():
    """Bid A is lowest stated price but should NOT be called cheapest comparable."""
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    northstar_cat = result.categories.get("Northstar Electrical Systems")
    # Category should be lowest_stated_price (not 'best' or 'recommended')
    assert northstar_cat == BidCategory.lowest_stated_price
    # Summary should not contain "best" or "recommended"
    summary_lower = result.summary.lower()
    assert "best vendor" not in summary_lower
    assert "recommend award" not in summary_lower


def test_bid_b_most_complete_scope():
    """Bid B includes commissioning and freight — most complete."""
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    apex_cat = result.categories.get("Apex Power Equipment")
    assert apex_cat == BidCategory.most_complete_scope


def test_bid_c_conditional_lead_time():
    """Bid C lead time is 'after approved submittal' — must be flagged."""
    result = run_bid_level(bid_source_ids=["bid_c"])
    cond_findings = [f for f in result.findings if "conditional" in f.type.lower() or
                     "approved submittal" in f.claim.lower()]
    assert cond_findings, "Conditional lead time not flagged for Bid C"
    assert all(f.citations for f in cond_findings)


def test_all_findings_have_citations():
    """Every finding must have at least one citation — no citation = invalid."""
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    for f in result.findings:
        assert f.citations, f"Finding '{f.finding_id}' has no citations — invalid"


def test_scope_comparison_matrix():
    """Scope comparison matrix built for all scope items."""
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    assert len(result.scope_comparison) > 0
    # Commissioning should show excluded for bid_a
    comm_items = [s for s in result.scope_comparison if "commission" in s.item.lower()]
    assert comm_items


def test_bid_prices_extracted():
    """Base prices extracted from all three bids."""
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    prices = {o.vendor_name: o.base_price for o in result.offers}
    # All three should have prices (synthetic data has explicit prices)
    for name, price in prices.items():
        assert price is not None, f"Missing price for {name}"
        assert price > 0
