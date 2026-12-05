"""
Citation engine tests.
Verifies: source existence checks, quote validation, locator generation.
"""
import pytest
from procuregrid.evidence import make_citation, validate_citation, search_content
from procuregrid.schemas import Citation


def test_citation_to_known_source():
    """Citation to registered source is valid."""
    cit = make_citation("bid_a", "Document header / Vendor identification", "Northstar Electrical Systems")
    valid, reason = validate_citation(cit)
    assert valid, f"Expected valid citation, got: {reason}"


def test_citation_to_unknown_source_raises():
    """Citation to unregistered source raises CitationError."""
    from procuregrid.evidence import CitationError
    with pytest.raises(CitationError, match="Unknown source_id"):
        make_citation("nonexistent_source_xyz", "Page 1", "some text")


def test_quote_too_long_is_truncated():
    """Quotes > 30 words are truncated automatically."""
    long_quote = " ".join(["word"] * 50)
    cit = make_citation("bid_a", "Section 1", long_quote)
    assert len(cit.quote.split()) <= 31  # 30 + potential ellipsis word


def test_quote_in_content_validates():
    """Quote that appears in source content is marked valid."""
    # "Commissioning by others" is in bid_a
    cit = make_citation("bid_a", "Exceptions section", "Commissioning by others")
    valid, reason = validate_citation(cit)
    assert valid, f"Quote should validate: {reason}"


def test_quote_not_in_content_invalidates():
    """Quote that does NOT appear in source content is marked invalid."""
    cit = Citation(
        source_id="bid_a",
        locator="Page 99",
        quote="This text definitely does not appear anywhere in the document xyz123",
        citation_valid=True,
    )
    valid, reason = validate_citation(cit)
    assert not valid, "Non-existent quote should fail validation"


def test_search_content_finds_keyword():
    """search_content returns snippet around keyword."""
    snippet = search_content("bid_a", ["commissioning"])
    assert snippet is not None
    assert "commission" in snippet.lower()


def test_search_content_returns_none_for_missing():
    """search_content returns None when keyword not found."""
    snippet = search_content("spec_01", ["xyzzy_nonexistent_keyword_42"])
    assert snippet is None
