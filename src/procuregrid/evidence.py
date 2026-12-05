"""
Citation engine and validation layer.
Every claim must be traceable to a source_id + locator + (optional) quote.
"""
from __future__ import annotations

import re
from typing import Any

from .schemas import Citation
from .source_registry import get_content, source_exists


class CitationError(ValueError):
    pass


def make_citation(source_id: str, locator: str, quote: str | None = None) -> Citation:
    """
    Build a Citation, validating source existence and quote length.
    Raises CitationError if invalid.
    """
    if not source_exists(source_id):
        raise CitationError(f"Unknown source_id: '{source_id}'")
    if quote and len(quote.split()) > 30:
        quote = " ".join(quote.split()[:30]) + "…"
    return Citation(source_id=source_id, locator=locator, quote=quote, citation_valid=True)


def validate_citation(c: Citation) -> tuple[bool, str]:
    """
    Return (valid, reason).
    Checks source exists and, if quote provided, that it appears in content.
    """
    if not source_exists(c.source_id):
        return False, f"source_id '{c.source_id}' not registered"
    if c.quote:
        content = get_content(c.source_id) or ""
        # Strip punctuation for loose match
        needle = re.sub(r"[^\w\s]", "", c.quote[:60]).lower()
        haystack = re.sub(r"[^\w\s]", "", content).lower()
        if needle not in haystack:
            return False, f"quote not found in source '{c.source_id}'"
    return True, "ok"


def validate_all_citations(citations: list[Citation]) -> list[dict]:
    """Return list of validation results for each citation."""
    results = []
    for c in citations:
        valid, reason = validate_citation(c)
        results.append({
            "source_id": c.source_id,
            "locator": c.locator,
            "valid": valid,
            "reason": reason,
        })
    return results


def search_content(source_id: str, keywords: list[str], window: int = 300) -> str | None:
    """
    Find the first keyword in source content; return a text window around it.
    Returns None if not found.
    """
    content = get_content(source_id)
    if not content:
        return None
    lower = content.lower()
    for kw in keywords:
        idx = lower.find(kw.lower())
        if idx != -1:
            start = max(0, idx - 50)
            end = min(len(content), idx + window)
            return content[start:end].strip()
    return None


def find_section(source_id: str, section_header: str) -> str | None:
    """
    Extract content under a named section heading.
    """
    content = get_content(source_id)
    if not content:
        return None
    idx = content.lower().find(section_header.lower())
    if idx == -1:
        return None
    # Take up to 1500 chars after the header
    snippet = content[idx: idx + 1500]
    return snippet.strip()


def locator_for_match(source_id: str, keyword: str) -> str:
    """Generate a human-readable locator string for a matched keyword."""
    content = get_content(source_id) or ""
    lower = content.lower()
    idx = lower.find(keyword.lower())
    if idx == -1:
        return f"Full document — keyword not located: '{keyword}'"
    # Approximate line number
    line_num = content[:idx].count("\n") + 1
    # Try to find section header above
    before = content[:idx]
    headers = re.findall(r"(?m)^[A-Z][A-Z ]{3,}:?$", before)
    section = headers[-1] if headers else "Body"
    return f"Line {line_num}, Section: {section}"
