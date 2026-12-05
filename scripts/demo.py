#!/usr/bin/env python3
"""
ProcureGrid Demo Script — Project Alpha 480V Switchgear Package
5-minute walkthrough matching the blueprint demo sequence.

Usage:
    python scripts/demo.py              # full demo (all steps)
    python scripts/demo.py --step bid   # BidLevel only
    python scripts/demo.py --step spec  # SpecCheck only
    python scripts/demo.py --step risk  # DeliveryRisk only
    python scripts/demo.py --step full  # full package review
"""
from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from procuregrid.state_store import init_db, upsert_job
from procuregrid.source_registry import load_project_alpha_sources
from procuregrid.schemas import (
    BidCategory, JobStatus, ProjectInfo, ReviewPackageRequest, RiskLevel, SpecStatus,
)
from procuregrid.specialists.bid_leveler import run_bid_level
from procuregrid.specialists.spec_checker import run_spec_check
from procuregrid.specialists.delivery_risk import run_delivery_risk
from procuregrid.workflow import run_package_review

JOB_ID = "demo_2026_alpha"
REQUIRED_DATE = date(2027, 3, 15)
SEP = "=" * 70


def p(text: str = ""):
    print(text)


def header(title: str):
    p()
    p(SEP)
    p(f"  {title}")
    p(SEP)


def step(text: str):
    p(f"  >> {text}")


def warn(text: str):
    p(f"  [!] {text}")


def ok(text: str):
    p(f"  [+] {text}")


def setup():
    header("SETUP — Loading Project Alpha Synthetic Data")
    init_db()
    upsert_job(
        job_id=JOB_ID,
        goal="Compare bids, verify submittal, assess delivery risk for 480V switchgear",
        project={"name": "Project Alpha", "package": "480V Switchgear", "currency": "USD"},
        status=JobStatus.pending.value,
        source_ids=["spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"],
    )
    recs = load_project_alpha_sources(JOB_ID)
    for r in recs:
        ok(f"Registered: {r.source_id:12s} ({r.source_type.value}) hash={r.file_hash}")
    p()
    warn("ALL DATA IS SYNTHETIC / FICTIONAL. For demonstration only.")


def demo_bid_level():
    header("STEP 1 — BidLevel: Compare Vendor Offers")
    p("  Analyzing 3 bids: Northstar Electrical, Apex Power, Cedar Gridworks")

    t0 = time.time()
    result = run_bid_level(bid_source_ids=["bid_a", "bid_b", "bid_c"])
    elapsed = time.time() - t0

    p()
    p(f"  {'VENDOR':<35} {'PRICE':>12}  {'COMM':>6}  {'LEAD TIME':<30}  CATEGORY")
    p("  " + "-" * 95)
    for offer in result.offers:
        price_str = f"${offer.base_price:>10,.0f}" if offer.base_price else "        N/A"
        comm_str = "EXCL" if offer.commissioning_included is False else ("incl" if offer.commissioning_included else "  ? ")
        cat = result.categories.get(offer.vendor_name, "")
        cat_str = cat.value if hasattr(cat, "value") else str(cat)
        p(f"  {offer.vendor_name:<35} {price_str}  {comm_str:>6}  {(offer.lead_time or 'N/A'):<30}  {cat_str}")

    p()
    p(f"  FINDINGS ({len(result.findings)}):")
    for f in result.findings:
        p(f"  [{f.severity.value.upper():>8}] {f.claim}")
        for cit in f.citations[:1]:
            p(f"             Source: {cit.source_id} | {cit.locator}")
            if cit.quote:
                p(f"             Quote:  \"{cit.quote[:80]}\"")

    p()
    p(f"  Confidence: {result.confidence:.0%}  |  Human review: {'YES' if result.requires_human_review else 'NO'}")
    p(f"  Latency: {elapsed:.2f}s")


def demo_spec_check():
    header("STEP 2 — SpecCheck: Submittal Compliance Matrix")
    p("  Checking Northstar submittal against Section 16340 spec")

    t0 = time.time()
    result = run_spec_check(spec_source_id="spec_01", submittal_source_ids=["submittal_a"])
    elapsed = time.time() - t0

    if result.model_examined:
        step(f"Model examined: {result.model_examined}")

    p()
    p(f"  {'REQ ID':<10} {'STATUS':<14} {'CONF':>5}  REQUIREMENT")
    p("  " + "-" * 80)
    for req in result.requirements[:15]:
        status_label = req.status.value.upper()
        marker = ">>>" if req.status in (SpecStatus.missing, SpecStatus.deviation) else "   "
        p(f"  {marker} {req.req_id:<8} {status_label:<14} {req.confidence:>4.0%}  {req.requirement[:50]}")

    p()
    p(f"  Compliant: {result.compliant_count}  |  Deviation: {result.deviation_count}  |  "
      f"Missing: {result.missing_count}  |  Unclear: {result.unclear_count}")

    missing = [r for r in result.requirements if r.status == SpecStatus.missing]
    if missing:
        p()
        warn(f"MISSING EVIDENCE for {len(missing)} requirement(s) — not marked compliant:")
        for r in missing[:3]:
            warn(f"  -> {r.req_id}: {r.requirement[:60]}")

    p()
    p(f"  Confidence: {result.confidence:.0%}  |  Human review: {'YES' if result.requires_human_review else 'NO'}")
    p(f"  Latency: {elapsed:.2f}s")


def demo_delivery_risk():
    header("STEP 3 — DeliveryRisk: Schedule Risk Screen")
    p(f"  Required on-site: {REQUIRED_DATE}  |  Assessment: rules-based screening")
    p("  Using Bid C (conditional lead time) + PO Log + Schedule")

    t0 = time.time()
    result = run_delivery_risk(
        required_on_site_date=REQUIRED_DATE,
        bid_source_ids=["bid_c"],
        po_log_source_ids=["po_log"],
        schedule_source_ids=["schedule_01"],
    )
    elapsed = time.time() - t0

    p()
    p(f"  RISK LEVEL : {result.risk_level.value.upper()}")
    p(f"  ASSESSMENT : {result.assessment_type}")

    if result.date_facts:
        p()
        p(f"  {'FACT':<35}  {'VALUE':<20}  BASIS")
        p("  " + "-" * 80)
        for df in result.date_facts:
            p(f"  {df.label:<35}  {str(df.value or 'N/A'):<20}  {df.basis or ''}")

    p()
    if result.delivery_window and result.delivery_window.earliest:
        step(f"Delivery window: {result.delivery_window.earliest} to {result.delivery_window.latest}")
    else:
        warn("Delivery window CANNOT be calculated — missing trigger date.")
        warn("Agent refuses to invent approval date or fake a forecast.")

    if result.risk_drivers:
        p()
        p("  RISK DRIVERS:")
        for d in result.risk_drivers:
            warn(d)

    for f in result.findings:
        p()
        p(f"  [{f.severity.value.upper()}] {f.claim}")
        for cit in f.citations[:1]:
            p(f"    Source: {cit.source_id} | {cit.locator}")

    if result.mitigation_questions:
        p()
        p("  MITIGATION QUESTIONS:")
        for q in result.mitigation_questions:
            p(f"  ? {q}")

    p()
    p(f"  Confidence: {result.confidence:.0%}  |  Human review: {'YES' if result.requires_human_review else 'NO'}")
    p(f"  Latency: {elapsed:.2f}s")


def demo_full_package():
    header("FULL PACKAGE REVIEW — All Specialists + Conflict Detection")

    t0 = time.time()
    req = ReviewPackageRequest(
        job_id=JOB_ID,
        goal="Compare bids, verify submittal compliance, and assess delivery risk for 480V switchgear",
        project=ProjectInfo(
            name="Project Alpha",
            package="480V Metal-Clad Switchgear",
            required_on_site_date=REQUIRED_DATE,
            currency="USD",
        ),
        source_ids=["spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"],
    )
    report = run_package_review(req)
    elapsed = time.time() - t0

    p()
    p(f"  OVERALL RESULT    : {report.overall_result.value.upper()}")
    p(f"  PACKAGE CONFIDENCE: {report.package_confidence:.0%}")
    p(f"  HUMAN REVIEW      : {'YES — required' if report.requires_human_review else 'NO'}")

    if report.conflicts:
        p()
        warn(f"{len(report.conflicts)} CONFLICT(S) DETECTED:")
        for c in report.conflicts:
            warn(f"  [{c.field}] {c.description}")
            for cit in c.citations[:1]:
                p(f"    Source: {cit.source_id} | {cit.locator}")

    if report.unresolved_questions:
        p()
        p(f"  UNRESOLVED QUESTIONS ({len(report.unresolved_questions)}):")
        for q in report.unresolved_questions[:8]:
            p(f"  ? {q}")

    p()
    p(f"  Specialist versions: {report.specialist_versions}")
    p(f"  Total latency: {elapsed:.2f}s")
    p()
    warn("HUMAN DECISION REQUIRED.")
    warn("ProcureGrid never makes an award decision. All procurement actions require human approval.")


def main():
    step_arg = "full"
    args = sys.argv[1:]
    if "--step" in args:
        idx = args.index("--step")
        if idx + 1 < len(args):
            step_arg = args[idx + 1]

    p()
    p(SEP)
    p("  ProcureGrid — Multi-Agent Procurement Review Platform")
    p("  V1: Deterministic rules + LLM extraction | Project Alpha Demo")
    p("  *** ALL VENDOR DATA IS SYNTHETIC / FICTIONAL ***")
    p(SEP)

    setup()

    if step_arg in ("bid", "full"):
        demo_bid_level()
    if step_arg in ("spec", "full"):
        demo_spec_check()
    if step_arg in ("risk", "full"):
        demo_delivery_risk()
    if step_arg == "full":
        demo_full_package()

    p()
    p(SEP)
    p("  Demo complete. Review findings above.")
    p("  Human decision required for any procurement action.")
    p(SEP)


if __name__ == "__main__":
    main()
