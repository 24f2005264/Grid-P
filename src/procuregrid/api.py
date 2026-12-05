"""
Grid-P REST API.

Runs on Starlette (available) with a FastAPI-compatible interface.
To use FastAPI instead: pip install fastapi and change the import at the top.

Endpoints:
  POST /register-source
  POST /load-demo-data/{job_id}
  POST /level-bids
  POST /check-submittal
  POST /assess-delivery-risk
  POST /review-package
  GET  /jobs/{job_id}
  GET  /jobs/{job_id}/events
  GET  /results/{job_id}
  GET  /health
"""
from __future__ import annotations

import json
import traceback
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from contextlib import asynccontextmanager
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.middleware import Middleware

from .schemas import (
    BidLevelResult,
    DeliveryRiskResult,
    JobStatus,
    PackageReport,
    ProjectInfo,
    ReviewPackageRequest,
    SourceType,
    SpecCheckResult,
)
from .source_registry import get_content, load_project_alpha_sources, register_text_source
from .specialists.bid_leveler import run_bid_level
from .specialists.delivery_risk import run_delivery_risk
from .specialists.spec_checker import run_spec_check
from .state_store import (
    _connect,
    get_events,
    get_job,
    init_db,
    list_sources_for_job,
    log_event,
    upsert_job,
)
from .workflow import run_package_review

DEMO_SOURCE_IDS = {"spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"}


async def homepage(request: Request):
    from starlette.responses import HTMLResponse
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Grid-P</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 700px; margin: 60px auto; padding: 0 20px; background: #0f1117; color: #e2e8f0; }
    h1 { font-size: 2rem; margin-bottom: 4px; }
    p.sub { color: #94a3b8; margin-top: 0; }
    .badge { display: inline-block; background: #22c55e; color: #fff; font-size: 11px; padding: 2px 8px; border-radius: 999px; vertical-align: middle; margin-left: 8px; }
    table { width: 100%; border-collapse: collapse; margin-top: 24px; }
    th { text-align: left; color: #64748b; font-size: 12px; text-transform: uppercase; padding: 6px 10px; border-bottom: 1px solid #1e293b; }
    td { padding: 10px 10px; border-bottom: 1px solid #1e293b; font-size: 14px; }
    td:first-child { font-family: monospace; color: #7dd3fc; white-space: nowrap; }
    td:nth-child(2) { color: #94a3b8; font-size: 12px; width: 60px; }
    a { color: #38bdf8; text-decoration: none; }
    .try { background: #1e293b; border-radius: 8px; padding: 16px 20px; margin-top: 32px; }
    .try code { font-size: 13px; color: #86efac; display: block; margin-top: 8px; }
    h3 { margin-bottom: 6px; font-size: 14px; color: #94a3b8; }
  </style>
</head>
<body>
  <h1>Grid-P <span class="badge">v1.0</span></h1>
  <p class="sub">Multi-Agent Construction Procurement Review Platform</p>

  <table>
    <tr><th>Endpoint</th><th>Method</th><th>Description</th></tr>
    <tr><td><a href="/health">/health</a></td><td>GET</td><td>Health check</td></tr>
    <tr><td>/load-demo-data/{job_id}</td><td>POST</td><td>Load Project Alpha synthetic demo data</td></tr>
    <tr><td>/level-bids</td><td>POST</td><td>Compare and normalize vendor bids</td></tr>
    <tr><td>/check-submittal</td><td>POST</td><td>Check submittal against spec requirements</td></tr>
    <tr><td>/assess-delivery-risk</td><td>POST</td><td>Rules-based delivery schedule screening</td></tr>
    <tr><td>/review-package</td><td>POST</td><td>Full package review (all 3 agents)</td></tr>
    <tr><td>/jobs/{job_id}</td><td>GET</td><td>Get job status</td></tr>
    <tr><td>/jobs/{job_id}/events</td><td>GET</td><td>Get audit event log</td></tr>
    <tr><td>/results/{job_id}</td><td>GET</td><td>Get review results</td></tr>
    <tr><td>/register-source</td><td>POST</td><td>Register a document source</td></tr>
  </table>

  <div class="try">
    <h3>Quick start — load demo data then run a full review:</h3>
    <code>curl -X POST http://localhost:8000/load-demo-data/demo_job</code>
    <code style="margin-top:8px">curl -X POST http://localhost:8000/review-package -H "Content-Type: application/json" -d "{\"job_id\":\"demo_job\",\"goal\":\"Review 480V switchgear\",\"source_ids\":[\"spec_01\",\"bid_a\",\"bid_b\",\"bid_c\",\"submittal_a\",\"po_log\",\"schedule_01\"]}"</code>
  </div>
</body>
</html>"""
    return HTMLResponse(html)


def _json(data: Any, status: int = 200) -> JSONResponse:
    if hasattr(data, "model_dump"):
        body = data.model_dump(mode="json")
    elif isinstance(data, dict):
        body = data
    else:
        body = str(data)
    return JSONResponse(body, status_code=status)


def _err(msg: str, status: int = 422) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


def _ensure_sources(source_ids: list[str]) -> str | None:
    missing = [sid for sid in source_ids if get_content(sid) is None]
    if missing:
        return (f"Source(s) not registered: {missing}. "
                f"Use POST /register-source or POST /load-demo-data/{{job_id}} first.")
    return None


def _auto_load_demo(job_id: str, source_ids: list[str]) -> None:
    if set(source_ids).issubset(DEMO_SOURCE_IDS):
        if any(get_content(sid) is None for sid in source_ids):
            load_project_alpha_sources(job_id)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

async def health(request: Request) -> JSONResponse:
    return _json({"status": "ok", "version": "1.0.0",
                  "mode": "deterministic_rules_plus_llm_extraction"})


async def register_source(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        job_id = body["job_id"]
        source_id = body["source_id"]
        filename = body["filename"]
        source_type = SourceType(body["source_type"])
        content = body["content"]
        provenance = body.get("provenance", "user_provided")
        rec = register_text_source(job_id, source_id, filename, source_type, content, provenance)
        return _json({"registered": True, "source_id": source_id, "hash": rec.file_hash})
    except Exception as exc:
        return _err(str(exc))


async def load_demo_data(request: Request) -> JSONResponse:
    job_id = request.path_params["job_id"]
    upsert_job(job_id=job_id, goal="Demo load",
               project={"name": "Project Alpha", "package": "480V Switchgear", "currency": "USD"},
               status=JobStatus.pending.value,
               source_ids=list(DEMO_SOURCE_IDS))
    recs = load_project_alpha_sources(job_id)
    return _json({"loaded": len(recs), "source_ids": [r.source_id for r in recs]})


async def level_bids(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        bid_sids = body.get("bid_source_ids", [])
        err = _ensure_sources(bid_sids)
        if err:
            return _err(err)
        result = run_bid_level(
            bid_source_ids=bid_sids,
            scope_source_id=body.get("scope_source_id"),
            assumptions=body.get("assumptions", ""),
        )
        if body.get("job_id"):
            log_event(body["job_id"], "api_level_bids", {"source_ids": bid_sids})
        return _json(result)
    except Exception as exc:
        return _err(f"{exc}\n{traceback.format_exc()}", 500)


async def check_submittal(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        spec_sid = body["spec_source_id"]
        sub_sids = body.get("submittal_source_ids", [])
        err = _ensure_sources([spec_sid] + sub_sids)
        if err:
            return _err(err)
        result = run_spec_check(spec_source_id=spec_sid, submittal_source_ids=sub_sids)
        return _json(result)
    except Exception as exc:
        return _err(f"{exc}\n{traceback.format_exc()}", 500)


async def assess_delivery_risk(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        ros_str = body.get("required_on_site_date")
        ros_date = date.fromisoformat(ros_str) if ros_str else None
        result = run_delivery_risk(
            required_on_site_date=ros_date,
            bid_source_ids=body.get("bid_source_ids", []),
            po_log_source_ids=body.get("po_log_source_ids", []),
            schedule_source_ids=body.get("schedule_source_ids", []),
        )
        return _json(result)
    except Exception as exc:
        return _err(f"{exc}\n{traceback.format_exc()}", 500)


async def review_package(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        source_ids = body.get("source_ids", [])
        project_data = body.get("project", {})
        job_id = body.get("job_id", f"pkg_{id(body)}")
        _auto_load_demo(job_id, source_ids)
        ros_str = project_data.get("required_on_site_date")
        req = ReviewPackageRequest(
            job_id=job_id,
            goal=body.get("goal", "Package review"),
            project=ProjectInfo(
                name=project_data.get("name", "Project"),
                package=project_data.get("package", "Equipment"),
                required_on_site_date=date.fromisoformat(ros_str) if ros_str else None,
                currency=project_data.get("currency", "USD"),
            ),
            source_ids=source_ids,
            requested_agents=body.get("requested_agents",
                                       ["bid_leveler", "spec_checker", "delivery_risk"]),
        )
        report = run_package_review(req)
        return _json(report)
    except Exception as exc:
        return _err(f"{exc}\n{traceback.format_exc()}", 500)


async def get_job_status(request: Request) -> JSONResponse:
    job_id = request.path_params["job_id"]
    job = get_job(job_id)
    if not job:
        return _err(f"Job '{job_id}' not found.", 404)
    sources = list_sources_for_job(job_id)
    return _json({**job, "source_count": len(sources)})


async def get_job_events(request: Request) -> JSONResponse:
    job_id = request.path_params["job_id"]
    events = get_events(job_id)
    return _json({"job_id": job_id, "event_count": len(events), "events": events})


async def get_results(request: Request) -> JSONResponse:
    job_id = request.path_params["job_id"]
    with _connect() as conn:
        rows = conn.execute(
            "SELECT specialist, output_json, status FROM steps WHERE job_id = ?", (job_id,)
        ).fetchall()
    if not rows:
        return _err(f"No results for job '{job_id}'.", 404)
    results = {}
    for row in rows:
        if row["output_json"] and row["status"] == "completed":
            results[row["specialist"]] = json.loads(row["output_json"])
    return _json({"job_id": job_id, "specialist_results": results})


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

routes = [
    Route("/health", health, methods=["GET"]),
    Route("/register-source", register_source, methods=["POST"]),
    Route("/load-demo-data/{job_id}", load_demo_data, methods=["POST"]),
    Route("/level-bids", level_bids, methods=["POST"]),
    Route("/check-submittal", check_submittal, methods=["POST"]),
    Route("/assess-delivery-risk", assess_delivery_risk, methods=["POST"]),
    Route("/", homepage, methods=["GET"]),
    Route("/review-package", review_package, methods=["POST"]),
    Route("/jobs/{job_id}", get_job_status, methods=["GET"]),
    Route("/jobs/{job_id}/events", get_job_events, methods=["GET"]),
    Route("/results/{job_id}", get_results, methods=["GET"]),
]

@asynccontextmanager
async def lifespan(app):
    init_db()
    print("\n" + "=" * 55)
    print("  Grid-P — Multi-Agent Procurement Review Platform")
    print("=" * 55)
    print("  API ready at:  http://localhost:8000")
    print("  Health check:  http://localhost:8000/health")
    print("  Load demo:     POST http://localhost:8000/load-demo-data/demo_job")
    print("=" * 55 + "\n")
    yield

app = Starlette(
    routes=routes,
    middleware=[
        Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    ],
    lifespan=lifespan,
)
