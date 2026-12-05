"""
MCP Server — ProcureGrid specialists exposed as MCP tools.
Amber (or any MCP client) can call these tools directly.
Each tool validates inputs, runs the specialist, and returns structured JSON.

Tools:
  1. level_bids       → BidLevelResult
  2. check_submittal  → SpecCheckResult
  3. assess_delivery_risk → DeliveryRiskResult
  4. review_package   → PackageReport
  5. get_job_status   → job metadata
  6. load_demo_data   → load synthetic Project Alpha sources
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any

try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp import types as mcp_types
    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False
    # Stub classes for type checking
    class Server:
        def __init__(self, name): pass
        def list_tools(self): return lambda f: f
        def call_tool(self): return lambda f: f
        async def run(self, *a, **kw): pass

from .data_loader import SYNTHETIC_SOURCES
from .schemas import (
    ProjectInfo,
    ReviewPackageRequest,
    SourceType,
)
from .source_registry import get_content, load_project_alpha_sources, register_text_source
from .specialists.bid_leveler import run_bid_level
from .specialists.delivery_risk import run_delivery_risk
from .specialists.spec_checker import run_spec_check
from .state_store import get_job, init_db, upsert_job
from .workflow import run_package_review

server = Server("procuregrid")

TOOL_DEFINITIONS = [
    {
        "name": "level_bids",
        "description": (
            "Compare and normalize vendor bids for the same equipment package. "
            "Extracts prices, lead times, exclusions, and scope coverage. "
            "Returns a comparable offer analysis with citations. "
            "NEVER recommends a winner without explicit scoring criteria. "
            "Requires sources to be registered first (use load_demo_data for Project Alpha demo)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "bid_source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of registered bid source IDs to compare",
                },
                "job_id": {
                    "type": "string",
                    "description": "Optional job ID for audit trail",
                },
            },
            "required": ["bid_source_ids"],
        },
    },
    {
        "name": "check_submittal",
        "description": (
            "Check supplier submittal evidence against specification requirements. "
            "Returns a requirement matrix: compliant / deviation / missing / unclear / not_applicable. "
            "Missing evidence returns 'missing', NEVER 'compliant'. "
            "Every result is cited to source document and page."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_source_id": {
                    "type": "string",
                    "description": "Registered source ID of the specification document",
                },
                "submittal_source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Registered source IDs of submittals / data sheets",
                },
                "job_id": {"type": "string"},
            },
            "required": ["spec_source_id", "submittal_source_ids"],
        },
    },
    {
        "name": "assess_delivery_risk",
        "description": (
            "Rules-based delivery schedule screening. "
            "Extracts lead times and dates from documents, calculates delivery windows. "
            "NEVER invents dates, approval dates, or statistical probabilities. "
            "Returns risk level: low / watch / high / unknown. "
            "If trigger date is missing for conditional lead time, returns 'unknown' — not a forecast."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "required_on_site_date": {
                    "type": "string",
                    "format": "date",
                    "description": "Required on-site date in YYYY-MM-DD format",
                },
                "bid_source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Bid document source IDs (for lead time extraction)",
                },
                "po_log_source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "PO log source IDs",
                },
                "schedule_source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Schedule document source IDs",
                },
                "job_id": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "review_package",
        "description": (
            "Full procurement package review: runs BidLevel, SpecCheck, and DeliveryRisk "
            "specialists in sequence, detects cross-agent conflicts, and composes a "
            "combined evidence-backed report. "
            "Output is never an automated award decision — human review always required."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Unique job identifier"},
                "goal": {"type": "string", "description": "Review objective in plain English"},
                "project_name": {"type": "string"},
                "package_name": {"type": "string"},
                "required_on_site_date": {"type": "string", "format": "date"},
                "source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of registered source IDs to include",
                },
            },
            "required": ["goal", "source_ids"],
        },
    },
    {
        "name": "load_demo_data",
        "description": (
            "Load all Project Alpha synthetic demo sources into the registry for a job. "
            "Returns list of loaded source IDs. Use before calling other tools with demo data. "
            "Demo includes 3 bids (Northstar, Apex, Cedar Gridworks), specification, submittal, "
            "PO log, and schedule. ALL data is synthetic/fictional."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Job ID to associate sources with"},
            },
            "required": ["job_id"],
        },
    },
    {
        "name": "get_job_status",
        "description": "Get the current status and metadata for a procurement review job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
            },
            "required": ["job_id"],
        },
    },
]


def _mcp_response(data: Any) -> str:
    """Serialize result to JSON string for MCP response."""
    if hasattr(data, "model_dump"):
        return json.dumps(data.model_dump(mode="json"), indent=2, default=str)
    return json.dumps(data, indent=2, default=str)


if MCP_AVAILABLE:
    @server.list_tools()
    async def list_tools():
        return [
            mcp_types.Tool(
                name=t["name"],
                description=t["description"],
                inputSchema=t["inputSchema"],
            )
            for t in TOOL_DEFINITIONS
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[mcp_types.TextContent]:
        init_db()
        try:
            result = _dispatch_tool(name, arguments)
            return [mcp_types.TextContent(type="text", text=_mcp_response(result))]
        except Exception as exc:
            error_payload = {
                "error": str(exc),
                "tool": name,
                "hint": "Ensure sources are registered. Use load_demo_data first for Project Alpha demo.",
            }
            return [mcp_types.TextContent(type="text", text=json.dumps(error_payload))]


def _dispatch_tool(name: str, args: dict) -> Any:
    """Route MCP tool calls to specialists. Shared with CLI."""
    init_db()

    if name == "load_demo_data":
        job_id = args.get("job_id", "demo_job")
        upsert_job(job_id=job_id, goal="Demo load",
                   project={"name": "Project Alpha", "package": "480V Switchgear", "currency": "USD"},
                   status="pending", source_ids=[s["source_id"] for s in SYNTHETIC_SOURCES])
        recs = load_project_alpha_sources(job_id)
        return {"loaded": len(recs), "source_ids": [r.source_id for r in recs]}

    elif name == "level_bids":
        bid_sids = args.get("bid_source_ids", [])
        _ensure_sids_available(bid_sids)
        return run_bid_level(bid_source_ids=bid_sids,
                             scope_source_id=args.get("scope_source_id"),
                             assumptions=args.get("assumptions", ""))

    elif name == "check_submittal":
        spec_sid = args["spec_source_id"]
        sub_sids = args.get("submittal_source_ids", [])
        _ensure_sids_available([spec_sid] + sub_sids)
        return run_spec_check(spec_source_id=spec_sid,
                              submittal_source_ids=sub_sids)

    elif name == "assess_delivery_risk":
        ros_str = args.get("required_on_site_date")
        ros_date = date.fromisoformat(ros_str) if ros_str else None
        return run_delivery_risk(
            required_on_site_date=ros_date,
            bid_source_ids=args.get("bid_source_ids", []),
            po_log_source_ids=args.get("po_log_source_ids", []),
            schedule_source_ids=args.get("schedule_source_ids", []),
        )

    elif name == "review_package":
        job_id = args.get("job_id", f"pkg_{id(args)}")
        source_ids = args.get("source_ids", [])
        # Auto-load demo if needed
        from .api import DEMO_SOURCE_IDS
        if set(source_ids).issubset(DEMO_SOURCE_IDS):
            if any(get_content(sid) is None for sid in source_ids):
                load_project_alpha_sources(job_id)
        req = ReviewPackageRequest(
            job_id=job_id,
            goal=args.get("goal", "Package review"),
            project=ProjectInfo(
                name=args.get("project_name", "Project Alpha"),
                package=args.get("package_name", "480V Switchgear"),
                required_on_site_date=date.fromisoformat(args["required_on_site_date"])
                    if args.get("required_on_site_date") else None,
            ),
            source_ids=source_ids,
        )
        return run_package_review(req)

    elif name == "get_job_status":
        job_id = args["job_id"]
        job = get_job(job_id)
        if not job:
            return {"error": f"Job '{job_id}' not found."}
        return job

    else:
        raise ValueError(f"Unknown tool: {name}")


def _ensure_sids_available(source_ids: list[str]) -> None:
    missing = [sid for sid in source_ids if get_content(sid) is None]
    if missing:
        raise ValueError(
            f"Sources not registered: {missing}. Call load_demo_data first."
        )


async def run_server():
    """Start the MCP stdio server."""
    if not MCP_AVAILABLE:
        raise RuntimeError("mcp package not installed. Run: pip install mcp")
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream,
                         server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(run_server())
