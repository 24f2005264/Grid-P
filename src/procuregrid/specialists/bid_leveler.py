"""
BidLevel Agent — V1: deterministic rules + LLM extraction.

Architecture:
1. For each bid source, run deterministic regex extraction first.
2. If OPENAI_API_KEY set, use LLM to fill gaps (unstructured clauses).
3. All decisions (category assignment, exclusion flags) are DETERMINISTIC rules.
4. LLM never classifies, recommends, or makes judgments.

Outputs one BidLevelResult per call, with full citations.
"""
from __future__ import annotations

import re
from typing import Any

from ..evidence import find_section, locator_for_match, make_citation, search_content
from ..llm_client import (
    extract_json,
    find_currency,
    find_price,
    find_weeks,
    keyword_in,
)
from ..schemas import (
    AgentStatus,
    BidCategory,
    BidLevelResult,
    Citation,
    Finding,
    Severity,
    ScopeItem,
    VendorOffer,
)
from ..source_registry import get_content

AGENT_VERSION = "1.0.0"

# Scope items every switchgear bid should address
SCOPE_CHECKLIST = [
    "base equipment",
    "factory testing",
    "freight / shipping",
    "commissioning",
    "startup support",
    "warranty",
    "engineering / drawings",
    "spare parts",
]

EXCLUSION_KEYWORDS = [
    "by others", "excluded", "not included", "not part of this offer",
    "commissioning by others", "freight not included", "taxes not included",
    "site work by others", "installation by others",
]


# ---------------------------------------------------------------------------
# Deterministic field extractor
# ---------------------------------------------------------------------------

def _extract_offer_deterministic(source_id: str, content: str) -> dict[str, Any]:
    """Extract fields using regex. Returns partial dict; gaps filled by LLM."""
    result: dict[str, Any] = {}

    # Vendor name — look for "Vendor:" or "From:" or "Submitted by:"
    for pat in [r"(?:Vendor|Submitted by|From):\s*(.+)", r"^([A-Z][A-Za-z ]+(?:Systems|Equipment|Gridworks|Electric|Power)[^\n]*)"]:
        m = re.search(pat, content, re.MULTILINE)
        if m:
            # Strip any "(FICTIONAL)" or similar parenthetical labels used in demo data
            name = m.group(1).strip()
            name = re.sub(r"\s*\(FICTIONAL\)\s*$", "", name, flags=re.IGNORECASE).strip()
            result["vendor_name"] = name
            break

    # Price
    price = find_price(content)
    if price:
        result["base_price"] = price

    # Currency
    cur = find_currency(content)
    if cur:
        result["currency"] = cur

    # Lead time
    weeks = find_weeks(content)
    if weeks:
        # Grab surrounding context
        m = re.search(r".{0,80}" + str(weeks) + r"\s*weeks?.{0,80}", content, re.IGNORECASE | re.DOTALL)
        result["lead_time"] = m.group(0).strip() if m else f"{weeks} weeks"

    # Quote validity
    m = re.search(r"(?:valid|validity)[^\n]{0,80}", content, re.IGNORECASE)
    if m:
        result["quote_validity"] = m.group(0).strip()

    # Warranty
    m = re.search(r"(?:warrant[y|ied])[^\n]{0,120}", content, re.IGNORECASE)
    if m:
        result["warranty"] = m.group(0).strip()

    # Payment terms
    m = re.search(r"(?:payment terms?|net\s*\d+)[^\n]{0,100}", content, re.IGNORECASE)
    if m:
        result["payment_terms"] = m.group(0).strip()

    # Commissioning included?
    if re.search(r"commission\w*\s*(?:by others|excluded|not included)", content, re.IGNORECASE):
        result["commissioning_included"] = False
    elif re.search(r"commission\w*\s*included", content, re.IGNORECASE):
        result["commissioning_included"] = True

    # Exceptions / exclusions block
    exceptions_text = find_section(source_id, "EXCEPTIONS") or find_section(source_id, "EXCLUSIONS") or ""
    if exceptions_text:
        result["_exceptions_text"] = exceptions_text

    # Assumptions block
    assumptions_text = find_section(source_id, "ASSUMPTIONS") or ""
    if assumptions_text:
        result["_assumptions_text"] = assumptions_text

    # Freight — match patterns like:
    #   "Freight: By others — not included"
    #   "Freight excluded"
    #   "freight not included"
    #   "Freight: By others"
    if re.search(
        r"freight[:\s]+(?:by others|excluded|not included)"
        r"|freight.*?(?:excluded|not included)"
        r"|freight\s*[-–—]\s*(?:by others|excluded|not included)",
        content, re.IGNORECASE
    ):
        result["freight"] = None  # explicitly excluded
        result["_freight_excluded"] = True
    else:
        fm = re.search(r"freight[^\n$]{0,30}\$\s*([\d,]+)", content, re.IGNORECASE)
        if fm:
            result["freight"] = float(fm.group(1).replace(",", ""))

    return result


def _llm_fill_gaps(source_id: str, content: str, partial: dict) -> dict:
    """Use LLM to fill missing structured fields. Pure extraction, no judgment."""
    missing_fields = [f for f in
        ["vendor_name", "lead_time", "quote_validity", "payment_terms", "warranty", "startup_support"]
        if f not in partial or not partial[f]
    ]
    if not missing_fields:
        return partial

    system_prompt = (
        "You are a data extraction assistant for construction procurement documents. "
        "Extract ONLY what is explicitly stated. Never invent values. "
        "Return JSON with keys: " + ", ".join(missing_fields) + ". "
        "If a field is not found, set it to null."
    )
    user_content = f"Extract from this vendor quotation:\n\n{content[:4000]}"
    extracted, meta = extract_json(system_prompt, user_content, missing_fields)
    for k, v in extracted.items():
        if k in missing_fields and v is not None:
            partial[k] = v
    partial["_llm_meta"] = meta
    return partial


# ---------------------------------------------------------------------------
# Scope coverage check
# ---------------------------------------------------------------------------

def _check_scope_coverage(content: str, vendor_name: str) -> tuple[list[str], list[str]]:
    """
    Returns (included_scope, excluded_scope) from SCOPE_CHECKLIST.
    Uses keyword matching — deterministic.
    """
    included, excluded = [], []
    lower = content.lower()

    for item in SCOPE_CHECKLIST:
        # Is it explicitly excluded?
        excl_patterns = [
            f"{item}.*(?:by others|excluded|not included)",
            f"(?:by others|excluded|not included).*{item}",
        ]
        is_excluded = any(re.search(p, lower) for p in excl_patterns)
        # Is it mentioned at all?
        is_mentioned = item.split("/")[0].strip() in lower

        if is_excluded:
            excluded.append(item)
        elif is_mentioned:
            included.append(item)

    return included, excluded


# ---------------------------------------------------------------------------
# Findings generator — DETERMINISTIC RULES ONLY
# ---------------------------------------------------------------------------

def _generate_findings(offers: list[VendorOffer], source_ids: list[str]) -> list[Finding]:
    findings: list[Finding] = []

    # Rule 1: Flag any offer missing commissioning
    for offer in offers:
        if offer.commissioning_included is False:
            cit = offer.field_citations.get("commissioning_included")
            if cit:
                findings.append(Finding(
                    finding_id=f"bid_{offer.vendor_name[:4].lower()}_no_commission",
                    type="exclusion",
                    claim=f"{offer.vendor_name}'s offer excludes commissioning. "
                          f"Comparable total cost is higher than stated base price.",
                    severity=Severity.high,
                    confidence=0.95,
                    citations=[cit],
                    recommended_follow_up="Obtain commissioning cost from this vendor or confirm it is covered elsewhere.",
                ))

    # Rule 2: Flag missing freight — scan content with updated pattern
    _FREIGHT_EXCL_PAT = re.compile(
        r"freight[:\s]+(?:by others|excluded|not included)"
        r"|freight.*?(?:excluded|not included)",
        re.IGNORECASE,
    )
    for offer in offers:
        src_content = get_content(offer.source_id) or ""
        if _FREIGHT_EXCL_PAT.search(src_content):
            cit = offer.field_citations.get("freight") or offer.field_citations.get("vendor_name")
            if cit:
                findings.append(Finding(
                    finding_id=f"bid_{offer.vendor_name[:4].lower()}_no_freight",
                    type="exclusion",
                    claim=f"{offer.vendor_name}'s offer excludes freight/shipping costs.",
                    severity=Severity.medium,
                    confidence=0.92,
                    citations=[cit],
                    recommended_follow_up="Request freight quote to include in comparable total.",
                ))

    # Rule 3: Lead time comparison — flag longest
    lead_times = [(o.vendor_name, find_weeks(o.lead_time or "")) for o in offers]
    valid_lt = [(n, w) for n, w in lead_times if w is not None]
    if len(valid_lt) >= 2:
        worst_name, worst_weeks = max(valid_lt, key=lambda x: x[1])
        worst_offer = next(o for o in offers if o.vendor_name == worst_name)
        cit = worst_offer.field_citations.get("lead_time")
        if cit:
            findings.append(Finding(
                finding_id=f"bid_{worst_name[:4].lower()}_long_lead",
                type="lead_time_risk",
                claim=f"{worst_name} has the longest quoted lead time ({worst_weeks} weeks). "
                      f"This may impact project schedule.",
                severity=Severity.medium,
                confidence=0.88,
                citations=[cit],
                recommended_follow_up="Confirm lead time basis (from PO, from approved submittal, etc.).",
            ))

    # Rule 4: Lead time stated conditionally
    for offer in offers:
        lt = offer.lead_time or ""
        if re.search(r"after approved submittal|after release|after PO|after receipt", lt, re.IGNORECASE):
            cit = offer.field_citations.get("lead_time")
            if cit:
                findings.append(Finding(
                    finding_id=f"bid_{offer.vendor_name[:4].lower()}_cond_lead",
                    type="conditional_lead_time",
                    claim=f"{offer.vendor_name} lead time is conditional: '{lt}'. "
                          f"Delivery window cannot be calculated without trigger date.",
                    severity=Severity.high,
                    confidence=0.97,
                    citations=[cit],
                    recommended_follow_up="Obtain submittal approval date or PO date to calculate earliest delivery.",
                ))

    # Rule 5: Quote validity — flag expired or missing
    for offer in offers:
        if not offer.quote_validity:
            cit = offer.field_citations.get("vendor_name")
            if cit:
                findings.append(Finding(
                    finding_id=f"bid_{offer.vendor_name[:4].lower()}_no_validity",
                    type="missing_data",
                    claim=f"Quote validity period not stated in {offer.vendor_name}'s offer.",
                    severity=Severity.medium,
                    confidence=0.9,
                    citations=[cit],
                    recommended_follow_up="Confirm quote is still valid before award.",
                ))

    return findings


# ---------------------------------------------------------------------------
# Category assignment — DETERMINISTIC
# ---------------------------------------------------------------------------

def _assign_categories(offers: list[VendorOffer]) -> dict[str, BidCategory]:
    categories: dict[str, BidCategory] = {}

    prices = [(o.vendor_name, o.base_price) for o in offers if o.base_price is not None]
    if prices:
        lowest_name = min(prices, key=lambda x: x[1])[0]
        # Only assign lowest_stated_price; never call it "best" or "comparable cheapest"
        categories[lowest_name] = BidCategory.lowest_stated_price

    # Most complete scope: fewest exclusions
    excl_counts = []
    for o in offers:
        content = get_content(o.source_id) or ""
        _, excluded = _check_scope_coverage(content, o.vendor_name)
        excl_counts.append((o.vendor_name, len(excluded)))
    if excl_counts:
        most_complete = min(excl_counts, key=lambda x: x[1])[0]
        if most_complete not in categories:
            categories[most_complete] = BidCategory.most_complete_scope

    # Shortest lead time
    lt_pairs = [(o.vendor_name, find_weeks(o.lead_time or "")) for o in offers]
    valid_lt = [(n, w) for n, w in lt_pairs if w is not None]
    if valid_lt:
        shortest = min(valid_lt, key=lambda x: x[1])[0]
        if shortest not in categories:
            categories[shortest] = BidCategory.shortest_lead_time

    # Needs clarification: missing price or conditional lead time
    for o in offers:
        if o.base_price is None or (o.lead_time and
                re.search(r"after approved|after release|after PO", o.lead_time, re.IGNORECASE)):
            categories[o.vendor_name] = BidCategory.needs_clarification

    return categories


# ---------------------------------------------------------------------------
# Main agent entrypoint
# ---------------------------------------------------------------------------

def run_bid_level(
    bid_source_ids: list[str],
    scope_source_id: str | None = None,
    assumptions: str = "",
) -> BidLevelResult:
    """
    Run BidLevel analysis on a list of bid source_ids.
    Returns a fully cited BidLevelResult.
    """
    offers: list[VendorOffer] = []
    all_source_ids = list(bid_source_ids)
    if scope_source_id:
        all_source_ids.append(scope_source_id)

    missing_info: list[str] = []
    normalization_notes: list[str] = []
    llm_modes: list[str] = []

    for sid in bid_source_ids:
        content = get_content(sid)
        if not content:
            missing_info.append(f"Source '{sid}' content unavailable.")
            continue

        # Step 1: deterministic extraction
        partial = _extract_offer_deterministic(sid, content)

        # Step 2: LLM gap-fill (safe, extraction-only)
        partial = _llm_fill_gaps(sid, content, partial)
        llm_meta = partial.pop("_llm_meta", {})
        if llm_meta.get("mode"):
            llm_modes.append(llm_meta["mode"])

        exceptions_text = partial.pop("_exceptions_text", "")
        assumptions_text = partial.pop("_assumptions_text", "")
        freight_excluded = partial.pop("_freight_excluded", False)

        # Build citations for each field
        field_citations: dict[str, Citation] = {}
        vendor_name = partial.get("vendor_name", f"Vendor [{sid}]")

        # Always cite the source for vendor name
        try:
            field_citations["vendor_name"] = make_citation(
                sid, "Document header / Vendor identification", vendor_name
            )
        except Exception:
            pass

        if partial.get("base_price"):
            loc = locator_for_match(sid, str(int(partial["base_price"])))
            try:
                field_citations["base_price"] = make_citation(sid, loc, f"${partial['base_price']:,.0f}")
            except Exception:
                pass

        if partial.get("lead_time"):
            loc = locator_for_match(sid, "weeks")
            try:
                field_citations["lead_time"] = make_citation(sid, loc, partial["lead_time"][:60])
            except Exception:
                pass

        if partial.get("commissioning_included") is False:
            loc = locator_for_match(sid, "commissioning")
            try:
                field_citations["commissioning_included"] = make_citation(
                    sid, loc or "Exceptions section",
                    "Commissioning by others" if "by others" in (exceptions_text or "").lower() else None
                )
            except Exception:
                pass

        if freight_excluded:
            loc = locator_for_match(sid, "freight")
            try:
                field_citations["freight"] = make_citation(sid, loc or "Exceptions section")
            except Exception:
                pass

        # Parse exceptions into list
        excl_lines = [
            ln.strip("- •").strip()
            for ln in (exceptions_text + "\n" + assumptions_text).splitlines()
            if ln.strip() and len(ln.strip()) > 5
        ]

        # Scope coverage
        included, excluded = _check_scope_coverage(content, vendor_name)

        offer = VendorOffer(
            vendor_name=vendor_name,
            source_id=sid,
            base_price=partial.get("base_price"),
            currency=partial.get("currency", "USD"),
            freight=partial.get("freight"),
            commissioning_included=partial.get("commissioning_included"),
            startup_support=partial.get("startup_support"),
            warranty=partial.get("warranty"),
            quote_validity=partial.get("quote_validity"),
            lead_time=partial.get("lead_time"),
            payment_terms=partial.get("payment_terms"),
            exceptions=excl_lines[:10],
            field_citations=field_citations,
        )
        offers.append(offer)

        if not partial.get("base_price"):
            missing_info.append(f"Base price not found in '{sid}'.")
        if not partial.get("lead_time"):
            missing_info.append(f"Lead time not found in '{sid}'.")

        normalization_notes.append(
            f"{vendor_name}: currency={offer.currency}, "
            f"commissioning={'included' if offer.commissioning_included else 'excluded' if offer.commissioning_included is False else 'not stated'}"
        )

    # Build scope comparison matrix
    scope_matrix: list[ScopeItem] = []
    for item in SCOPE_CHECKLIST:
        vendor_coverage: dict[str, str | None] = {}
        for offer in offers:
            content = get_content(offer.source_id) or ""
            _, excluded = _check_scope_coverage(content, offer.vendor_name)
            included, _ = _check_scope_coverage(content, offer.vendor_name)
            if item in excluded:
                vendor_coverage[offer.vendor_name] = "excluded"
            elif item in included:
                vendor_coverage[offer.vendor_name] = "included"
            else:
                vendor_coverage[offer.vendor_name] = "not_stated"
        scope_matrix.append(ScopeItem(item=item, vendor_coverage=vendor_coverage))

    # Generate findings — deterministic rules
    findings = _generate_findings(offers, bid_source_ids)

    # Assign categories
    categories = _assign_categories(offers)

    # Confidence: reduce if missing data
    base_confidence = 0.9
    if missing_info:
        base_confidence -= 0.05 * len(missing_info)
    base_confidence = max(0.3, base_confidence)

    # Human review flag
    needs_review = any(f.severity in (Severity.high, Severity.critical) for f in findings)

    # Vendor questions
    vendor_questions: list[str] = []
    for offer in offers:
        if offer.commissioning_included is False:
            vendor_questions.append(
                f"{offer.vendor_name}: Provide commissioning cost as an adder or confirm responsibility assignment."
            )
        if offer.freight is None:
            vendor_questions.append(
                f"{offer.vendor_name}: Confirm freight/shipping terms and cost."
            )
        if not offer.quote_validity:
            vendor_questions.append(
                f"{offer.vendor_name}: Confirm quote validity period."
            )

    # Summary
    if offers:
        vendor_names = ", ".join(o.vendor_name for o in offers)
        lowest = next((o for o in offers if categories.get(o.vendor_name) == BidCategory.lowest_stated_price), None)
        summary = (
            f"Analyzed {len(offers)} vendor offer(s): {vendor_names}. "
            + (f"Lowest stated price: {lowest.vendor_name} (${lowest.base_price:,.0f} {lowest.currency}). " if lowest and lowest.base_price else "")
            + f"Found {len(findings)} finding(s). "
            + ("Human review required due to high-severity findings." if needs_review else "")
        )
    else:
        summary = "No offers could be extracted from provided sources."

    return BidLevelResult(
        status=AgentStatus.ok if offers else AgentStatus.partial,
        summary=summary,
        findings=findings,
        missing_information=missing_info,
        confidence=base_confidence,
        requires_human_review=needs_review,
        review_reason="High-severity exclusions or missing comparable data detected." if needs_review else "",
        source_ids_used=all_source_ids,
        offers=offers,
        scope_comparison=scope_matrix,
        categories=categories,
        normalization_notes=normalization_notes,
        vendor_questions=vendor_questions,
    )
