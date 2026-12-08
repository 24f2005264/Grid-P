"""
Grid-P MCP Server
=================
Exposes Grid-P's three specialist agents as MCP tools so that any
MCP-compatible orchestrator (e.g. Amber / Kaya) can call them directly
over stdio without touching the HTTP API.

Tools
-----
load_demo_data          Load Project Alpha synthetic dataset for a job.
level_bids              Compare and normalise vendor bids side-by-side.
check_submittal         Verify supplier submittal against spec requirements.
assess_delivery_risk    Rules-based delivery schedule risk screen.
review_package          Full package review (all three agents + conflicts).
get_job_status          Fetch current status and metadata for a job.

Design principles (V1)
----------------------
* All judgment / classification is deterministic Python — LLM is an
  optional extraction helper only, never a decision-maker.
* Every finding is cited to a registered source document.
* Missing evidence → "missing" status, never inferred as "compliant".
* The server never makes an award recommendation — human review required.

Usage
-----
    # stdio (MCP default):
    python -m procuregrid.mcp_server

    # from an MCP client config (e.g. Claude Desktop / Amber):
    {
      "mcpServers": {
        "grid-p": {
          "command": "python",
          "args": ["-m", "procuregrid.mcp_server"],
          "cwd": "/path/to/Grid-P/src"
        }
      }
    }
"""
from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Annotated, Any

# ---------------------------------------------------------------------------
# MCP imports — graceful stub if package absent
# ---------------------------------------------------------------------------
try:
    from mcp.server.mcpserver import MCPServer

    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False

# ---------------------------------------------------------------------------
# Internal imports
# ---------------------------------------------------------------------------
from .data_loader import SYNTHETIC_SOURCES
from .schemas import ProjectInfo, ReviewPackageRequest
from .source_registry import get_content, load_project_alpha_sources
from .specialists.bid_leveler import run_bid_level
from .specialists.delivery_risk import run_delivery_risk
from .specialists.spec_checker import run_spec_check
from .state_store import get_job, init_db, upsert_job
from .workflow import run_package_review

# ---------------------------------------------------------------------------
# Serialisation helper
# ---------------------------------------------------------------------------


def _serialise(data: Any) -> str:
    """
    Serialise a Pydantic model or plain dict to a pretty-printed JSON string.

    Parameters
    ----------
    data:
        Any value returned by a specialist or workflow function.
        Pydantic v2 models are dumped via ``model_dump(mode="json")``;
        plain Python objects fall back to the standard ``json.dumps``
        with a ``str`` default for non-serialisable types (dates, Decimals).

    Returns
    -------
    str
        Pretty-printed JSON string safe to return as MCP tool output.
    """
    if hasattr(data, "model_dump"):
        return json.dumps(data.model_dump(mode="json"), indent=2, default=str)
    return json.dumps(data, indent=2, default=str)


# ---------------------------------------------------------------------------
# Guard helper
# ---------------------------------------------------------------------------


def _assert_sources_registered(source_ids: list[str]) -> None:
    """
    Raise ValueError if any source ID has not been registered in the registry.

    Parameters
    ----------
    source_ids:
        List of source IDs expected to be in the in-memory registry.

    Raises
    ------
    ValueError
        With a list of the unregistered IDs and instructions to fix.
    """
    missing = [sid for sid in source_ids if get_content(sid) is None]
    if missing:
        raise ValueError(
            f"Source(s) not registered: {missing}. "
            "Call load_demo_data first (for demo data) or "
            "POST /register-source (for custom documents)."
        )


# ---------------------------------------------------------------------------
# MCP server  (only constructed when the mcp package is installed)
# ---------------------------------------------------------------------------

server: "MCPServer | None" = None

if MCP_AVAILABLE:
    server = MCPServer(
        name="grid-p",
        description=(
            "Multi-agent construction procurement review platform. "
            "Runs three specialist agents (BidLevel, SpecCheck, DeliveryRisk) "
            "using deterministic rules — LLM is used for extraction only, "
            "never for decisions. All findings are cited to source documents."
        ),
    )

    # =========================================================================
    # Tool: load_demo_data
    # =========================================================================

    @server.tool(
        description=(
            "Load all Project Alpha synthetic demo sources into the registry for a job. "
            "Returns the list of registered source IDs. "
            "MUST be called before any other tool when using the built-in demo dataset. "
            "Demo includes: Section 16340 specification, three vendor bids "
            "(Northstar Electrical, Apex Power Equipment, Cedar Gridworks), "
            "Northstar submittal, PO log, and project schedule. "
            "ALL data is fictional / synthetic — for demonstration only."
        )
    )
    async def load_demo_data(
        job_id: Annotated[
            str,
            "Unique identifier for this procurement review job. "
            "All sources and findings will be associated with this ID.",
        ],
    ) -> str:
        """
        Load all synthetic Project Alpha demo documents into the source registry.

        This is the first tool to call when exploring Grid-P with its built-in
        demo dataset.  It populates the in-memory source registry so that all
        other tools can locate content by source ID.

        Parameters
        ----------
        job_id:
            Unique job identifier used to group sources and audit events.

        Returns
        -------
        str
            JSON object: ``{"loaded": N, "source_ids": [...], "note": "..."}``
        """
        init_db()
        upsert_job(
            job_id=job_id,
            goal="Demo load — Project Alpha 480V Switchgear",
            project={
                "name": "Project Alpha",
                "package": "480V Metal-Clad Switchgear",
                "currency": "USD",
            },
            status="pending",
            source_ids=[s["source_id"] for s in SYNTHETIC_SOURCES],
        )
        records = load_project_alpha_sources(job_id)
        return _serialise(
            {
                "loaded": len(records),
                "source_ids": [r.source_id for r in records],
                "note": "ALL data is synthetic / fictional — for demonstration only.",
            }
        )

    # =========================================================================
    # Tool: level_bids
    # =========================================================================

    @server.tool(
        description=(
            "Compare and normalise vendor bids for the same equipment package. "
            "Extracts prices, lead times, exclusions (commissioning, freight), "
            "warranty terms, and scope coverage for each bid. "
            "Returns a levelled offer table with deterministic findings and citations. "
            "Does NOT recommend a winner — award decisions require human review. "
            "Sources must be registered first; call load_demo_data for the demo dataset."
        )
    )
    async def level_bids(
        bid_source_ids: Annotated[
            list[str],
            "Registered source IDs for the bid documents to compare. "
            "Each ID must have been registered via /register-source or load_demo_data.",
        ],
        scope_source_id: Annotated[
            str | None,
            "Optional source ID of the scope-of-work / specification document "
            "used to check bid completeness. Omit to use the default checklist.",
        ] = None,
        job_id: Annotated[
            str,
            "Job ID for audit trail.",
        ] = "default_job",
        assumptions: Annotated[
            str,
            "Procurement-team assumptions to record alongside findings, "
            "e.g. 'Commissioning cost estimated at 3% of equipment price.'",
        ] = "",
    ) -> str:
        """
        Deterministic bid levelling across multiple vendor quotes.

        Extracts and normalises price, lead time, warranty, payment terms,
        scope inclusions / exclusions, and BOD model numbers from each bid.
        Outputs a structured comparison table with finding citations.

        Parameters
        ----------
        bid_source_ids:
            Registered source IDs for the bids to compare (minimum 1).
        scope_source_id:
            Optional spec / scope document to check bid completeness against.
        job_id:
            Job identifier for the audit event log.
        assumptions:
            Free-text procurement-team notes recorded in the finding set.

        Returns
        -------
        str
            JSON ``BidLevelResult`` with ``offers``, ``findings``,
            ``completeness_flags``, and ``recommendation_note``.
        """
        init_db()
        _assert_sources_registered(bid_source_ids)
        result = run_bid_level(
            bid_source_ids=bid_source_ids,
            scope_source_id=scope_source_id,
            assumptions=assumptions,
        )
        return _serialise(result)

    # =========================================================================
    # Tool: check_submittal
    # =========================================================================

    @server.tool(
        description=(
            "Check supplier submittal evidence against specification requirements. "
            "Returns a requirement-by-requirement compliance matrix: "
            "compliant | deviation | missing | unclear | not_applicable. "
            "CRITICAL RULE: missing evidence is ALWAYS 'missing', "
            "NEVER inferred as 'compliant'. Every compliant status requires a cited quote. "
            "Use this to verify electrical ratings (kA, A, V), standard compliance "
            "(UL, IEEE, NEMA), model number consistency, and document completeness."
        )
    )
    async def check_submittal(
        spec_source_id: Annotated[
            str,
            "Registered source ID of the specification / requirements document.",
        ],
        submittal_source_ids: Annotated[
            list[str],
            "Registered source IDs of supplier submittal documents "
            "(data sheets, drawings, test reports). Can be multiple.",
        ],
        job_id: Annotated[
            str,
            "Job ID for audit trail.",
        ] = "default_job",
    ) -> str:
        """
        Requirement-by-requirement compliance check for a supplier submittal.

        Compares each extracted specification requirement against the evidence
        found in the submittal documents.  Missing evidence is always flagged
        as ``"missing"`` — never assumed compliant.

        Parameters
        ----------
        spec_source_id:
            Registered source ID of the governing specification document.
        submittal_source_ids:
            One or more registered source IDs for the submitted data packages.
        job_id:
            Job identifier for audit trail.

        Returns
        -------
        str
            JSON ``SubmittalCheckResult`` with ``requirements`` (compliance matrix),
            ``summary_counts``, and ``overall_status``.
        """
        init_db()
        _assert_sources_registered([spec_source_id] + submittal_source_ids)
        result = run_spec_check(
            spec_source_id=spec_source_id,
            submittal_source_ids=submittal_source_ids,
        )
        return _serialise(result)

    # =========================================================================
    # Tool: assess_delivery_risk
    # =========================================================================

    @server.tool(
        description=(
            "Rules-based delivery schedule risk screen. "
            "Extracts lead times and key dates from bid / schedule documents, "
            "then calculates whether equipment can arrive on site before the required date. "
            "Returns risk level: low | watch | high | unknown. "
            "NEVER invents dates or probabilities. "
            "If lead time is conditional and the trigger date is unknown, risk = UNKNOWN. "
            "All date arithmetic is deterministic Python datetime — no LLM estimation."
        )
    )
    async def assess_delivery_risk(
        required_on_site_date: Annotated[
            str | None,
            "Required on-site date in ISO 8601 format (YYYY-MM-DD). "
            "If omitted, extracted from schedule documents.",
        ] = None,
        bid_source_ids: Annotated[
            list[str],
            "Registered source IDs of bid documents (for lead time extraction).",
        ] = [],
        po_log_source_ids: Annotated[
            list[str],
            "Registered source IDs of PO log documents "
            "(for submittal approval and PO issue dates).",
        ] = [],
        schedule_source_ids: Annotated[
            list[str],
            "Registered source IDs of project schedule documents "
            "(for required on-site dates and float).",
        ] = [],
        job_id: Annotated[
            str,
            "Job ID for audit trail.",
        ] = "default_job",
    ) -> str:
        """
        Deterministic delivery schedule risk assessment.

        Extracts lead times from bid documents and compares against the
        required on-site date.  Risk is classified by buffer (days between
        projected arrival and required date):

        * ``low``     — buffer ≥ 20 days
        * ``watch``   — buffer 1–19 days
        * ``high``    — buffer ≤ 0 days (late or on the wire)
        * ``unknown`` — insufficient date data to calculate

        Parameters
        ----------
        required_on_site_date:
            Target on-site date (ISO 8601).  Extracted from schedules if omitted.
        bid_source_ids:
            Bids to extract lead times from.
        po_log_source_ids:
            PO logs to extract approval / issue dates from.
        schedule_source_ids:
            Schedule documents to extract required dates and float from.
        job_id:
            Job identifier for audit trail.

        Returns
        -------
        str
            JSON ``DeliveryRiskResult`` with ``risk_level``, ``buffer_days``,
            ``lead_time_days``, ``projected_arrival``, and ``findings``.
        """
        init_db()
        ros_date: date | None = (
            date.fromisoformat(required_on_site_date)
            if required_on_site_date
            else None
        )
        result = run_delivery_risk(
            required_on_site_date=ros_date,
            bid_source_ids=bid_source_ids,
            po_log_source_ids=po_log_source_ids,
            schedule_source_ids=schedule_source_ids,
        )
        return _serialise(result)

    # =========================================================================
    # Tool: review_package
    # =========================================================================

    @server.tool(
        description=(
            "Full procurement package review. "
            "Runs BidLevel, SpecCheck, and DeliveryRisk specialists in sequence, "
            "detects cross-agent conflicts (model number mismatch, lead time discrepancy), "
            "and returns a combined evidence-backed report with an overall result. "
            "Overall result: approved | needs_clarification | rejected. "
            "IMPORTANT: Never makes an award decision. "
            "Output is a structured evidence package for human review."
        )
    )
    async def review_package(
        goal: Annotated[
            str,
            "Plain-English objective, "
            "e.g. 'Compare three bids for 480V switchgear and verify Northstar submittal.'",
        ],
        source_ids: Annotated[
            list[str],
            "All registered source IDs to include in this review. "
            "The workflow runner routes each source to the right specialist "
            "based on its registered source_type.",
        ],
        job_id: Annotated[
            str,
            "Unique job identifier for audit trail and idempotency.",
        ] = "pkg_review",
        project_name: Annotated[
            str,
            "Name of the construction project, e.g. 'Project Alpha'.",
        ] = "Project Alpha",
        package_name: Annotated[
            str,
            "Equipment / package name, e.g. '480V Metal-Clad Switchgear'.",
        ] = "480V Switchgear",
        required_on_site_date: Annotated[
            str | None,
            "Required on-site date (YYYY-MM-DD) for delivery risk calculation.",
        ] = None,
    ) -> str:
        """
        Orchestrated full-package procurement review.

        Runs all three Grid-P specialists in order:

        1. **BidLevel** — normalises prices, lead times, exclusions.
        2. **SpecCheck** — requirement-by-requirement compliance matrix.
        3. **DeliveryRisk** — schedule buffer calculation.

        Then runs conflict detection across all three result sets (e.g. a model
        number stated in a bid that differs from the submittal).

        Auto-loads Project Alpha demo sources if demo source IDs are provided
        but haven't been registered yet.

        Parameters
        ----------
        goal:
            Human-readable review objective logged in the audit trail.
        source_ids:
            All source IDs for this review.  At least one is required.
        job_id:
            Unique job identifier.
        project_name:
            Project name, stored in the job record.
        package_name:
            Equipment package name, stored in the job record.
        required_on_site_date:
            ISO 8601 date for delivery risk arithmetic.

        Returns
        -------
        str
            JSON ``PackageReviewResult`` with ``overall_result``, ``bid_level``,
            ``spec_check``, ``delivery_risk``, ``conflicts``, and
            ``summary_findings``.
        """
        init_db()

        # Auto-load demo sources if needed
        demo_ids = {s["source_id"] for s in SYNTHETIC_SOURCES}
        if set(source_ids).issubset(demo_ids):
            if any(get_content(sid) is None for sid in source_ids):
                load_project_alpha_sources(job_id)

        ros_str = required_on_site_date
        request = ReviewPackageRequest(
            job_id=job_id,
            goal=goal,
            project=ProjectInfo(
                name=project_name,
                package=package_name,
                required_on_site_date=date.fromisoformat(ros_str) if ros_str else None,
            ),
            source_ids=source_ids,
        )
        result = run_package_review(request)
        return _serialise(result)

    # =========================================================================
    # Tool: get_job_status
    # =========================================================================

    @server.tool(
        description=(
            "Fetch the current status and metadata for a procurement review job. "
            "Returns goal, source IDs, status (pending | running | complete | failed), "
            "and timestamps. Use to check whether a previous review run completed "
            "or to retrieve a job record for audit purposes."
        )
    )
    async def get_job_status(
        job_id: Annotated[
            str,
            "The job ID to look up.",
        ],
    ) -> str:
        """
        Retrieve the stored metadata and status for a Grid-P job.

        Parameters
        ----------
        job_id:
            The job identifier to look up.

        Returns
        -------
        str
            JSON job record, or ``{"error": "..."}`` if the job is not found.
        """
        init_db()
        job = get_job(job_id)
        if job is None:
            return _serialise(
                {"error": f"Job '{job_id}' not found. Has it been created yet?"}
            )
        return _serialise(job)


# ---------------------------------------------------------------------------
# Synchronous dispatch  (used by tests, CLI, and REST API)
# ---------------------------------------------------------------------------


def dispatch(name: str, args: dict[str, Any]) -> Any:
    """
    Synchronous tool dispatcher — same logic as the MCP tool functions.

    Routes a tool call by name to the appropriate specialist.  Used by the
    test suite, the REST API, and the demo script so that the core logic
    can be exercised without an MCP client.

    Parameters
    ----------
    name:
        Tool name, e.g. ``"level_bids"``.
    args:
        Arguments dict (same keys as the MCP tool parameters).

    Returns
    -------
    Any
        Pydantic model or plain dict — the raw result before JSON serialisation.

    Raises
    ------
    ValueError
        For unknown tool names or unregistered source IDs.
    """
    init_db()

    if name == "load_demo_data":
        job_id: str = args.get("job_id", "demo_job")
        upsert_job(
            job_id=job_id,
            goal="Demo load — Project Alpha 480V Switchgear",
            project={"name": "Project Alpha", "package": "480V Metal-Clad Switchgear", "currency": "USD"},
            status="pending",
            source_ids=[s["source_id"] for s in SYNTHETIC_SOURCES],
        )
        records = load_project_alpha_sources(job_id)
        return {
            "loaded": len(records),
            "source_ids": [r.source_id for r in records],
            "note": "ALL data is synthetic / fictional — for demonstration only.",
        }

    elif name == "level_bids":
        bid_ids: list[str] = args.get("bid_source_ids", [])
        _assert_sources_registered(bid_ids)
        return run_bid_level(
            bid_source_ids=bid_ids,
            scope_source_id=args.get("scope_source_id"),
            assumptions=args.get("assumptions", ""),
        )

    elif name == "check_submittal":
        spec_sid: str = args["spec_source_id"]
        sub_sids: list[str] = args.get("submittal_source_ids", [])
        _assert_sources_registered([spec_sid] + sub_sids)
        return run_spec_check(spec_source_id=spec_sid, submittal_source_ids=sub_sids)

    elif name == "assess_delivery_risk":
        ros_str: str | None = args.get("required_on_site_date")
        return run_delivery_risk(
            required_on_site_date=date.fromisoformat(ros_str) if ros_str else None,
            bid_source_ids=args.get("bid_source_ids", []),
            po_log_source_ids=args.get("po_log_source_ids", []),
            schedule_source_ids=args.get("schedule_source_ids", []),
        )

    elif name == "review_package":
        job_id = args.get("job_id", f"pkg_{id(args)}")
        source_ids: list[str] = args.get("source_ids", [])
        demo_ids = {s["source_id"] for s in SYNTHETIC_SOURCES}
        if set(source_ids).issubset(demo_ids):
            if any(get_content(sid) is None for sid in source_ids):
                load_project_alpha_sources(job_id)
        ros_str = args.get("required_on_site_date")
        request = ReviewPackageRequest(
            job_id=job_id,
            goal=args.get("goal", "Package review"),
            project=ProjectInfo(
                name=args.get("project_name", "Project Alpha"),
                package=args.get("package_name", "480V Switchgear"),
                required_on_site_date=date.fromisoformat(ros_str) if ros_str else None,
            ),
            source_ids=source_ids,
        )
        return run_package_review(request)

    elif name == "get_job_status":
        job = get_job(args["job_id"])
        if job is None:
            return {"error": f"Job '{args['job_id']}' not found."}
        return job

    else:
        valid = ["load_demo_data", "level_bids", "check_submittal",
                 "assess_delivery_risk", "review_package", "get_job_status"]
        raise ValueError(f"Unknown tool: '{name}'. Valid tools are: {valid}")


# ---------------------------------------------------------------------------
# Entry point — stdio MCP server
# ---------------------------------------------------------------------------


async def _run_server() -> None:
    """
    Start the Grid-P MCP server on stdio.

    The server speaks the MCP protocol over stdin / stdout so that any
    MCP-compatible client (Claude Desktop, Amber, custom orchestrator)
    can spawn it as a subprocess and call its tools.

    Raises
    ------
    RuntimeError
        If the ``mcp`` package is not installed.
    """
    if not MCP_AVAILABLE or server is None:
        raise RuntimeError(
            "The 'mcp' package is not installed. "
            "Run:  pip install mcp>=2.0"
        )
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(_run_server())
