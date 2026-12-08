"""
SpecCheck Agent — V1: deterministic rules + LLM extraction.

Process:
1. Parse specification into atomic requirements (deterministic regex/section parser).
2. For each requirement, search the submittal for evidence (keyword + LLM extraction).
3. Classify result with DETERMINISTIC rules:
   - value found and matches → compliant
   - value found but differs → deviation
   - no evidence found → missing  (NEVER compliant)
   - ambiguous text → unclear
4. Return full requirement matrix with citations.
"""
from __future__ import annotations

import re
from typing import Any

from ..evidence import find_section, locator_for_match, make_citation, search_content
from ..llm_client import extract_json
from ..schemas import (
    AgentStatus,
    Citation,
    Finding,
    RequirementCheck,
    Severity,
    SpecCheckResult,
    SpecStatus,
)
from ..source_registry import get_content

AGENT_VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# Specification parser — deterministic
# ---------------------------------------------------------------------------

REQUIREMENT_PATTERNS = [
    # "4000A rating" / "65kA interrupting"
    r"(?P<req>\d+[\d,\.]*\s*(?:A|kA|V|kV|HP|kW|MVA|Hz|°C|AWG|NEMA)\b[^\n]*)",
    # "UL listed" / "NEMA 4X" / "IEEE C37.20" etc.
    r"(?P<req>(?:UL|IEEE|NEMA|IEC|ANSI|ASTM|CSA|ETL)\s*[\w\.]+[^\n]*)",
    # Explicit "shall" statements
    r"(?P<req>[^.\n]{10,120}shall[^.\n]{5,80})",
    # Bulleted items
    r"^[\s]*[-•]\s*(?P<req>.{10,120})$",
]


def _parse_requirements(spec_content: str) -> list[dict]:
    """
    Extract atomic requirements from specification text.
    Returns list of {req_id, requirement, raw_text, context}.
    """
    reqs = []
    seen = set()
    req_id = 1

    lines = spec_content.splitlines()
    for i, line in enumerate(lines):
        line_stripped = line.strip()
        if not line_stripped or len(line_stripped) < 8:
            continue

        for pat in REQUIREMENT_PATTERNS:
            m = re.search(pat, line, re.IGNORECASE | re.MULTILINE)
            if m:
                raw = m.group("req").strip()
                normalized = re.sub(r"\s+", " ", raw.lower())
                if normalized in seen or len(normalized) < 8:
                    continue
                seen.add(normalized)
                reqs.append({
                    "req_id": f"REQ-{req_id:03d}",
                    "requirement": raw,
                    "line_num": i + 1,
                    "context": line_stripped,
                })
                req_id += 1
                break

    return reqs


# ---------------------------------------------------------------------------
# Value extractor — deterministic + LLM assist
# ---------------------------------------------------------------------------

def _extract_numeric_value(text: str) -> tuple[float | None, str]:
    """Return (value, unit) from text like '4000 A' or '65kA'."""
    m = re.search(r"([\d,\.]+)\s*(A|kA|V|kV|HP|kW|MVA|Hz|°C|%)\b", text, re.IGNORECASE)
    if m:
        val = float(m.group(1).replace(",", ""))
        unit = m.group(2).upper()
        return val, unit
    return None, ""


def _normalize_value(text: str) -> str:
    """Lowercase, strip whitespace, remove punctuation for loose comparison."""
    return re.sub(r"[^\w\d\s]", "", text.lower()).strip()


def _values_match(req_text: str, evidence_text: str) -> bool:
    """
    Deterministic comparison of requirement vs evidence.
    For numeric values, checks exact match (same unit normalized).
    For standards (UL, NEMA, IEEE), checks string inclusion.
    """
    req_val, req_unit = _extract_numeric_value(req_text)
    ev_val, ev_unit = _extract_numeric_value(evidence_text)

    if req_val is not None and ev_val is not None:
        # Normalize kA ↔ A etc.
        def to_base(v: float, u: str) -> float:
            if u == "KA":
                return v * 1000
            if u == "KV":
                return v * 1000
            return v
        return abs(to_base(req_val, req_unit) - to_base(ev_val, ev_unit)) < 1e-6 * max(abs(req_val), abs(ev_val), 1)

    # String-based: check if requirement keyword appears in evidence
    req_norm = _normalize_value(req_text)
    ev_norm = _normalize_value(evidence_text)

    # Check for key terms
    req_keywords = req_norm.split()
    return any(kw in ev_norm for kw in req_keywords if len(kw) > 3)


def _search_submittal_for_requirement(
    req: dict, submittal_source_id: str
) -> tuple[str | None, str | None]:
    """
    Search submittal content for evidence of a requirement.
    Returns (evidence_snippet, locator) or (None, None) if not found.
    """
    content = get_content(submittal_source_id)
    if not content:
        return None, None

    req_text = req["requirement"]

    # Build keywords from requirement (numbers, standard names, key nouns)
    keywords = []
    # Extract numbers
    nums = re.findall(r"\d[\d,.]*", req_text)
    keywords.extend(nums)
    # Extract standard names
    standards = re.findall(r"(?:UL|IEEE|NEMA|IEC|ANSI|CSA)\s*[\w\.]+", req_text, re.IGNORECASE)
    keywords.extend(standards)
    # Key noun phrases
    nouns = re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*", req_text)
    keywords.extend(nouns[:3])

    # Try direct search
    for kw in keywords:
        snippet = search_content(submittal_source_id, [kw])
        if snippet:
            loc = locator_for_match(submittal_source_id, kw)
            return snippet[:200], loc

    return None, None


def _llm_classify_evidence(
    requirement: str, evidence: str | None
) -> tuple[SpecStatus, float, str]:
    """
    Use LLM for ambiguous cases only. Deterministic rules handle clear cases.
    Returns (status, confidence, notes).
    """
    if evidence is None:
        return SpecStatus.missing, 1.0, "No evidence found in submittal."

    # Check for explicit DEVIATION marker in evidence (must precede compliant check)
    # Submittals sometimes include the keyword but flag it as a deviation
    if re.search(r"\bDEVIATION\b|\bEXCEPTION\b|\bnot standard\b|\boptional.{0,30}not standard\b", evidence, re.IGNORECASE):
        return SpecStatus.deviation, 0.92, "Explicit deviation or 'not standard' flag found in evidence."

    # Try deterministic first
    if _values_match(requirement, evidence):
        return SpecStatus.compliant, 0.9, "Value matched deterministically."

    # Check for "not shown/provided/specified/given" → data is absent → missing
    # Must run BEFORE deviation check because "not shown" contains "not"
    not_shown_pats = [
        r"\bnot\s+shown\b",
        r"\bnot\s+provided\b",
        r"\bnot\s+specified\b",
        r"\bnot\s+given\b",
        r"\bnot\s+listed\b",
        r"\bnot\s+included\b",
        r"\bsee\s+catalog\b",    # common submittal cop-out
        r"\bsee\s+cut\s*sheet\b",
    ]
    if any(re.search(p, evidence, re.IGNORECASE) for p in not_shown_pats):
        return SpecStatus.missing, 0.9, "Evidence explicitly states data is absent."

    # Check for explicit deviation markers
    # Use whole-word matching to avoid "not" matching inside words like "note", "annotated"
    deviation_markers = [r"\bdoes not\b", r"\bcannot\b", r"\bn/a\b", r"\bna\b", r"\bdeviates\b", r"\bexception\b"]
    if any(re.search(m, evidence, re.IGNORECASE) for m in deviation_markers):
        return SpecStatus.deviation, 0.85, "Deviation markers found in evidence."

    # Unclear — use LLM to resolve
    system_prompt = (
        "You are a technical compliance checker. "
        "Given a specification requirement and submittal evidence, "
        "classify the status as EXACTLY one of: compliant, deviation, unclear, not_applicable. "
        "Rules: if evidence clearly meets the requirement → compliant. "
        "If evidence clearly shows a different value → deviation. "
        "If evidence is ambiguous or partially matches → unclear. "
        "Return JSON: {\"status\": \"...\", \"confidence\": 0.0-1.0, \"notes\": \"...\"}"
    )
    user_content = f"Requirement: {requirement}\n\nEvidence from submittal: {evidence}"
    result, meta = extract_json(system_prompt, user_content)

    if meta.get("mode") == "deterministic":
        return SpecStatus.unclear, 0.5, "LLM unavailable; classified as unclear."

    status_str = result.get("status", "unclear")
    try:
        status = SpecStatus(status_str)
    except ValueError:
        status = SpecStatus.unclear
    confidence = float(result.get("confidence", 0.6))
    notes = str(result.get("notes", ""))

    return status, confidence, notes


# ---------------------------------------------------------------------------
# Main agent entrypoint
# ---------------------------------------------------------------------------

def run_spec_check(
    spec_source_id: str,
    submittal_source_ids: list[str],
) -> SpecCheckResult:
    """
    Run SpecCheck against one specification and one or more submittals.
    """
    spec_content = get_content(spec_source_id)
    if not spec_content:
        return SpecCheckResult(
            status=AgentStatus.failed,
            summary="Specification source not available.",
            confidence=0.0,
            missing_information=[f"Source '{spec_source_id}' content unavailable."],
            source_ids_used=[spec_source_id] + submittal_source_ids,
        )

    # Merge submittal content
    submittal_primary = submittal_source_ids[0] if submittal_source_ids else None
    submittal_content_all = ""
    for sid in submittal_source_ids:
        c = get_content(sid) or ""
        submittal_content_all += "\n" + c

    # Extract model/part number from submittal
    model_match = re.search(r"(?:Model|Part No|Model No)[:\s]+([A-Z0-9\-]+)", submittal_content_all, re.IGNORECASE)
    model_examined = model_match.group(1) if model_match else None

    # Parse specification into atomic requirements
    raw_reqs = _parse_requirements(spec_content)

    if not raw_reqs:
        return SpecCheckResult(
            status=AgentStatus.partial,
            summary="No parseable requirements found in specification.",
            confidence=0.4,
            missing_information=["Specification did not yield parseable requirement lines."],
            source_ids_used=[spec_source_id] + submittal_source_ids,
        )

    # Check each requirement
    checks: list[RequirementCheck] = []
    findings: list[Finding] = []
    missing_info: list[str] = []
    reviewer_questions: list[str] = []
    all_source_ids = [spec_source_id] + submittal_source_ids

    for req in raw_reqs:
        # Build spec citation
        try:
            spec_cit = make_citation(
                spec_source_id,
                f"Line {req['line_num']}",
                req["requirement"][:60],
            )
        except Exception:
            continue

        # Search each submittal
        evidence_snippet: str | None = None
        evidence_loc: str | None = None
        evidence_sid: str | None = None

        for sid in submittal_source_ids:
            snippet, loc = _search_submittal_for_requirement(req, sid)
            if snippet:
                evidence_snippet = snippet
                evidence_loc = loc
                evidence_sid = sid
                break

        # Classify
        status, conf, notes = _llm_classify_evidence(req["requirement"], evidence_snippet)

        # Build submitted citation
        submitted_cit: Citation | None = None
        if evidence_snippet and evidence_sid and evidence_loc:
            try:
                submitted_cit = make_citation(
                    evidence_sid,
                    evidence_loc,
                    evidence_snippet[:60],
                )
            except Exception:
                submitted_cit = None

        check = RequirementCheck(
            req_id=req["req_id"],
            requirement=req["requirement"],
            spec_citation=spec_cit,
            submitted_value=evidence_snippet,
            submitted_citation=submitted_cit,
            status=status,
            notes=notes,
            confidence=conf,
        )
        checks.append(check)

        # Generate findings for deviations and missing
        if status == SpecStatus.missing:
            searched_in = ", ".join(submittal_source_ids) if submittal_source_ids else "no submittals"
            missing_info.append(
                f"{req['req_id']}: No evidence for '{req['requirement']}' in [{searched_in}]."
            )
            findings.append(Finding(
                finding_id=f"spec_{req['req_id']}_missing",
                type="missing_evidence",
                claim=f"No submittal evidence found for requirement: '{req['requirement']}'.",
                severity=Severity.high,
                confidence=conf,
                citations=[spec_cit],
                recommended_follow_up=f"Request supplier to provide documentation for: {req['requirement']}",
            ))
            reviewer_questions.append(
                f"Requirement {req['req_id']} '{req['requirement']}': no evidence in submittal. Request clarification."
            )

        elif status == SpecStatus.deviation:
            cits = [spec_cit]
            if submitted_cit:
                cits.append(submitted_cit)
            findings.append(Finding(
                finding_id=f"spec_{req['req_id']}_deviation",
                type="deviation",
                claim=f"Submittal evidence deviates from requirement: '{req['requirement']}'. Evidence: '{evidence_snippet[:80] if evidence_snippet else 'N/A'}'.",
                severity=Severity.high,
                confidence=conf,
                citations=cits,
                recommended_follow_up=f"Engineer review required for deviation on {req['req_id']}.",
            ))
            reviewer_questions.append(
                f"Requirement {req['req_id']}: submittal appears to deviate. Confirm acceptability."
            )

        elif status == SpecStatus.unclear:
            reviewer_questions.append(
                f"Requirement {req['req_id']} '{req['requirement']}': evidence is ambiguous. Manual review needed."
            )

    # Overall confidence
    if checks:
        avg_conf = sum(c.confidence for c in checks) / len(checks)
        # Penalty for missing / deviation
        penalty = 0.05 * (sum(1 for c in checks if c.status in (SpecStatus.missing, SpecStatus.deviation)))
        overall_conf = max(0.2, avg_conf - penalty)
    else:
        overall_conf = 0.3

    needs_review = any(c.status in (SpecStatus.deviation, SpecStatus.missing) for c in checks)

    n_missing = sum(1 for c in checks if c.status == SpecStatus.missing)
    n_dev = sum(1 for c in checks if c.status == SpecStatus.deviation)
    n_ok = sum(1 for c in checks if c.status == SpecStatus.compliant)

    summary = (
        f"Checked {len(checks)} requirement(s) against {len(submittal_source_ids)} submittal(s). "
        f"Compliant: {n_ok}, Deviation: {n_dev}, Missing: {n_missing}. "
        + (f"Model examined: {model_examined}. " if model_examined else "")
        + ("Human review required." if needs_review else "")
    )

    return SpecCheckResult(
        status=AgentStatus.ok if checks else AgentStatus.partial,
        summary=summary,
        findings=findings,
        missing_information=missing_info,
        confidence=overall_conf,
        requires_human_review=needs_review,
        review_reason="Deviations or missing evidence detected." if needs_review else "",
        source_ids_used=all_source_ids,
        model_examined=model_examined,
        requirements=checks,
        reviewer_questions=reviewer_questions,
    )
