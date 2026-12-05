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
    html = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Grid-P</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,sans-serif;background:#0f1117;color:#e2e8f0;min-height:100vh}
header{background:#0f1117;border-bottom:1px solid #1e293b;padding:16px 32px;display:flex;align-items:center;gap:12px}
header h1{font-size:1.4rem;font-weight:700}
.badge{background:#22c55e;color:#fff;font-size:10px;padding:2px 8px;border-radius:999px}
.tagline{color:#64748b;font-size:13px;margin-left:auto}
.layout{display:flex;height:calc(100vh - 57px)}
nav{width:220px;background:#0a0d14;border-right:1px solid #1e293b;padding:16px 0;flex-shrink:0}
nav button{display:block;width:100%;text-align:left;padding:10px 20px;background:none;border:none;color:#94a3b8;font-size:13px;cursor:pointer;transition:all .15s}
nav button:hover{background:#1e293b;color:#e2e8f0}
nav button.active{background:#1e3a5f;color:#38bdf8;border-left:3px solid #38bdf8}
nav .nav-section{padding:8px 20px 4px;font-size:10px;text-transform:uppercase;color:#334155;letter-spacing:.08em}
main{flex:1;overflow-y:auto;padding:32px}
.panel{display:none}.panel.active{display:block}
h2{font-size:1.1rem;font-weight:600;margin-bottom:4px}
.desc{color:#64748b;font-size:13px;margin-bottom:20px}
.card{background:#1e293b;border-radius:10px;padding:20px;margin-bottom:16px}
label{display:block;font-size:12px;color:#94a3b8;margin-bottom:6px;margin-top:12px}
label:first-child{margin-top:0}
input,textarea,select{width:100%;background:#0f1117;border:1px solid #334155;border-radius:6px;color:#e2e8f0;padding:8px 12px;font-size:13px;font-family:inherit;outline:none}
input:focus,textarea:focus{border-color:#38bdf8}
textarea{resize:vertical;min-height:80px}
.row{display:flex;gap:10px}
.row>*{flex:1}
btn,button.btn{display:inline-flex;align-items:center;gap:6px;padding:9px 18px;border-radius:6px;border:none;cursor:pointer;font-size:13px;font-weight:500;transition:all .15s}
button.btn-primary{background:#2563eb;color:#fff}
button.btn-primary:hover{background:#1d4ed8}
button.btn-primary:disabled{background:#334155;color:#64748b;cursor:not-allowed}
button.btn-secondary{background:#1e293b;color:#94a3b8;border:1px solid #334155}
button.btn-secondary:hover{background:#334155;color:#e2e8f0}
button.btn-green{background:#16a34a;color:#fff}
button.btn-green:hover{background:#15803d}
.result-box{background:#0a0d14;border:1px solid #1e293b;border-radius:8px;padding:16px;margin-top:16px;font-size:13px;line-height:1.6}
.result-box pre{white-space:pre-wrap;word-break:break-word;color:#94a3b8}
.spinner{display:none;width:16px;height:16px;border:2px solid #334155;border-top-color:#38bdf8;border-radius:50%;animation:spin .6s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.tag{display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:600}
.tag-high{background:#450a0a;color:#f87171}
.tag-medium{background:#431407;color:#fb923c}
.tag-low{background:#052e16;color:#4ade80}
.tag-unknown{background:#1e293b;color:#94a3b8}
.tag-compliant{background:#052e16;color:#4ade80}
.tag-deviation{background:#450a0a;color:#f87171}
.tag-missing{background:#1e1b4b;color:#a78bfa}
.finding{background:#0f1117;border-left:3px solid #334155;padding:10px 14px;margin:8px 0;border-radius:0 6px 6px 0}
.finding.high{border-color:#ef4444}
.finding.medium{border-color:#f97316}
.finding.low{border-color:#22c55e}
.cite{font-size:11px;color:#64748b;margin-top:4px}
.cite em{color:#38bdf8;font-style:normal}
table.matrix{width:100%;border-collapse:collapse;font-size:12px}
table.matrix th{text-align:left;color:#64748b;padding:6px 10px;border-bottom:1px solid #1e293b}
table.matrix td{padding:7px 10px;border-bottom:1px solid #0f1117}
.conflict-box{background:#2d1515;border:1px solid #7f1d1d;border-radius:8px;padding:12px 16px;margin:8px 0}
.summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:20px}
.stat{background:#1e293b;border-radius:8px;padding:14px;text-align:center}
.stat .val{font-size:1.6rem;font-weight:700;color:#38bdf8}
.stat .lbl{font-size:11px;color:#64748b;margin-top:2px}
.alert{padding:12px 16px;border-radius:8px;margin:12px 0;font-size:13px}
.alert-warn{background:#1c1400;border:1px solid #854d0e;color:#fbbf24}
.alert-ok{background:#052e16;border:1px solid #166534;color:#4ade80}
.alert-err{background:#2d0808;border:1px solid #991b1b;color:#f87171}
.section-title{font-size:11px;text-transform:uppercase;color:#64748b;letter-spacing:.08em;margin:20px 0 10px}
</style>
</head>
<body>
<header>
  <h1>Grid-P</h1><span class="badge">v1.0</span>
  <span class="tagline">Multi-Agent Construction Procurement Review</span>
</header>
<div class="layout">
  <nav>
    <div class="nav-section">Demo</div>
    <button class="active" onclick="show('demo')">🚀 Quick Demo</button>
    <div class="nav-section">Agents</div>
    <button onclick="show('bid')">📊 Bid Comparison</button>
    <button onclick="show('spec')">✅ Spec Check</button>
    <button onclick="show('risk')">⏱ Delivery Risk</button>
    <button onclick="show('pkg')">📦 Full Package</button>
    <div class="nav-section">Tools</div>
    <button onclick="show('register')">📄 Register Source</button>
  </nav>
  <main>

    <!-- DEMO PANEL -->
    <div id="panel-demo" class="panel active">
      <h2>Quick Demo — Project Alpha</h2>
      <p class="desc">Load synthetic 480V switchgear data (3 fictional vendors) and run a full package review in one click.</p>
      <div class="card">
        <label>Job ID</label>
        <input id="demo-job" value="demo_job"/>
        <div style="margin-top:16px;display:flex;gap:10px;flex-wrap:wrap">
          <button class="btn btn-green" onclick="runDemo()"><span id="demo-spin" class="spinner"></span>Load Demo Data + Full Review</button>
          <button class="btn btn-secondary" onclick="loadOnly()">Load Data Only</button>
        </div>
      </div>
      <div id="demo-result"></div>
    </div>

    <!-- BID PANEL -->
    <div id="panel-bid" class="panel">
      <h2>Bid Comparison</h2>
      <p class="desc">Compare vendor bids side by side. Paste source IDs (comma-separated) or use demo data.</p>
      <div class="card">
        <label>Bid Source IDs (comma-separated)</label>
        <input id="bid-sids" value="bid_a, bid_b, bid_c" placeholder="bid_a, bid_b, bid_c"/>
        <label>Job ID (optional)</label>
        <input id="bid-job" value="demo_job"/>
        <div style="margin-top:16px">
          <button class="btn btn-primary" onclick="runBid()"><span id="bid-spin" class="spinner"></span>Compare Bids</button>
        </div>
      </div>
      <div id="bid-result"></div>
    </div>

    <!-- SPEC PANEL -->
    <div id="panel-spec" class="panel">
      <h2>Spec Check</h2>
      <p class="desc">Check a supplier submittal against specification requirements.</p>
      <div class="card">
        <label>Spec Source ID</label>
        <input id="spec-sid" value="spec_01"/>
        <label>Submittal Source IDs (comma-separated)</label>
        <input id="sub-sids" value="submittal_a"/>
        <label>Job ID (optional)</label>
        <input id="spec-job" value="demo_job"/>
        <div style="margin-top:16px">
          <button class="btn btn-primary" onclick="runSpec()"><span id="spec-spin" class="spinner"></span>Check Submittal</button>
        </div>
      </div>
      <div id="spec-result"></div>
    </div>

    <!-- RISK PANEL -->
    <div id="panel-risk" class="panel">
      <h2>Delivery Risk</h2>
      <p class="desc">Rules-based schedule screening. Never invents dates or probabilities.</p>
      <div class="card">
        <label>Required On-Site Date</label>
        <input id="risk-date" type="date" value="2027-03-15"/>
        <label>Bid Source IDs</label>
        <input id="risk-bids" value="bid_c"/>
        <label>PO Log Source IDs</label>
        <input id="risk-po" value="po_log"/>
        <label>Schedule Source IDs</label>
        <input id="risk-sched" value="schedule_01"/>
        <div style="margin-top:16px">
          <button class="btn btn-primary" onclick="runRisk()"><span id="risk-spin" class="spinner"></span>Assess Delivery Risk</button>
        </div>
      </div>
      <div id="risk-result"></div>
    </div>

    <!-- PACKAGE PANEL -->
    <div id="panel-pkg" class="panel">
      <h2>Full Package Review</h2>
      <p class="desc">Run all three agents (BidLevel + SpecCheck + DeliveryRisk) with conflict detection.</p>
      <div class="card">
        <label>Job ID</label>
        <input id="pkg-job" value="demo_job"/>
        <label>Goal</label>
        <input id="pkg-goal" value="Compare bids, verify submittal, assess delivery risk for 480V switchgear"/>
        <label>Project Name</label>
        <input id="pkg-proj" value="Project Alpha"/>
        <label>Package Name</label>
        <input id="pkg-pkg" value="480V Metal-Clad Switchgear"/>
        <label>Required On-Site Date</label>
        <input id="pkg-date" type="date" value="2027-03-15"/>
        <label>Source IDs (comma-separated)</label>
        <input id="pkg-sids" value="spec_01, bid_a, bid_b, bid_c, submittal_a, po_log, schedule_01"/>
        <div style="margin-top:16px">
          <button class="btn btn-primary" onclick="runPkg()"><span id="pkg-spin" class="spinner"></span>Run Full Review</button>
        </div>
      </div>
      <div id="pkg-result"></div>
    </div>

    <!-- REGISTER PANEL -->
    <div id="panel-register" class="panel">
      <h2>Register Document Source</h2>
      <p class="desc">Upload your own document text to analyze with Grid-P agents.</p>
      <div class="card">
        <div class="row">
          <div>
            <label>Source ID (unique name)</label>
            <input id="reg-sid" placeholder="my_bid_1"/>
          </div>
          <div>
            <label>Vendor / Author Name</label>
            <input id="reg-vendor" placeholder="Vendor Co."/>
          </div>
        </div>
        <div class="row" style="margin-top:0">
          <div>
            <label>Source Type</label>
            <select id="reg-type">
              <option value="bid">Bid</option>
              <option value="specification">Specification</option>
              <option value="submittal">Submittal</option>
              <option value="po_log">PO Log</option>
              <option value="schedule">Schedule</option>
            </select>
          </div>
          <div>
            <label>Job ID</label>
            <input id="reg-job" value="demo_job"/>
          </div>
        </div>
        <label>Document Text</label>
        <textarea id="reg-content" style="min-height:160px" placeholder="Paste the full document text here..."></textarea>
        <div style="margin-top:16px">
          <button class="btn btn-primary" onclick="runRegister()"><span id="reg-spin" class="spinner"></span>Register Source</button>
        </div>
      </div>
      <div id="reg-result"></div>
    </div>

  </main>
</div>

<script>
const BASE = '';

function show(name) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
  document.getElementById('panel-' + name).classList.add('active');
  event.currentTarget.classList.add('active');
}

function spin(id, on) {
  document.getElementById(id).style.display = on ? 'inline-block' : 'none';
}

function sids(val) {
  return val.split(',').map(s => s.trim()).filter(Boolean);
}

async function api(method, path, body) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body) opts.body = JSON.stringify(body);
  const r = await fetch(BASE + path, opts);
  return r.json();
}

function tag(cls, text) {
  return `<span class="tag tag-${cls}">${text}</span>`;
}

function severityTag(s) {
  if (!s) return '';
  const m = { high: 'high', medium: 'medium', low: 'low', critical: 'high' };
  return tag(m[s] || 'unknown', s.toUpperCase());
}

function statusTag(s) {
  if (!s) return '';
  const m = { compliant: 'compliant', deviation: 'deviation', missing: 'missing', unclear: 'unknown', not_applicable: 'unknown' };
  return tag(m[s] || 'unknown', s.toUpperCase());
}

function riskTag(r) {
  const m = { high: 'high', watch: 'medium', low: 'compliant', unknown: 'unknown' };
  return tag(m[r] || 'unknown', (r || 'unknown').toUpperCase());
}

function findings(list) {
  if (!list || !list.length) return '<p style="color:#64748b;font-size:13px">No findings.</p>';
  return list.map(f => {
    const cit = (f.citations || []).slice(0, 1).map(c =>
      `<div class="cite">📎 <em>${c.source_id}</em> · ${c.locator || ''}${c.quote ? ` — "${c.quote.slice(0,80)}"` : ''}</div>`
    ).join('');
    return `<div class="finding ${f.severity || ''}">
      ${severityTag(f.severity)} <strong style="font-size:13px;margin-left:6px">${f.claim}</strong>
      ${cit}
    </div>`;
  }).join('');
}

function showResult(id, html) {
  document.getElementById(id).innerHTML = `<div class="result-box">${html}</div>`;
}

function showErr(id, err) {
  document.getElementById(id).innerHTML = `<div class="alert alert-err">❌ ${err}</div>`;
}

// ── DEMO ──
async function loadOnly() {
  const jid = document.getElementById('demo-job').value.trim() || 'demo_job';
  spin('demo-spin', true);
  try {
    const r = await api('POST', `/load-demo-data/${jid}`);
    showResult('demo-result', `<div class="alert alert-ok">✅ Loaded ${r.loaded} sources: ${(r.source_ids||[]).join(', ')}</div>`);
  } catch(e) { showErr('demo-result', e); }
  spin('demo-spin', false);
}

async function runDemo() {
  const jid = document.getElementById('demo-job').value.trim() || 'demo_job';
  spin('demo-spin', true);
  document.getElementById('demo-result').innerHTML = '<div class="alert alert-warn">⏳ Running all three agents... this may take a few seconds.</div>';
  try {
    await api('POST', `/load-demo-data/${jid}`);
    const r = await api('POST', '/review-package', {
      job_id: jid,
      goal: 'Compare bids, verify submittal, assess delivery risk for 480V switchgear',
      project_name: 'Project Alpha',
      package_name: '480V Metal-Clad Switchgear',
      required_on_site_date: '2027-03-15',
      source_ids: ['spec_01','bid_a','bid_b','bid_c','submittal_a','po_log','schedule_01']
    });
    showResult('demo-result', renderPackage(r));
  } catch(e) { showErr('demo-result', String(e)); }
  spin('demo-spin', false);
}

// ── BID ──
async function runBid() {
  spin('bid-spin', true);
  try {
    const r = await api('POST', '/level-bids', {
      job_id: document.getElementById('bid-job').value.trim(),
      bid_source_ids: sids(document.getElementById('bid-sids').value)
    });
    showResult('bid-result', renderBid(r));
  } catch(e) { showErr('bid-result', String(e)); }
  spin('bid-spin', false);
}

function renderBid(r) {
  const offers = (r.offers || []);
  const rows = offers.map(o => `<tr>
    <td><strong>${o.vendor_name}</strong></td>
    <td>${o.base_price ? '$' + o.base_price.toLocaleString() : '—'}</td>
    <td>${o.lead_time || '—'}</td>
    <td>${o.commissioning_included === false ? tag('deviation','EXCL') : o.commissioning_included ? tag('compliant','Incl') : '—'}</td>
    <td>${o.freight_included === false ? tag('deviation','EXCL') : o.freight_included ? tag('compliant','Incl') : '—'}</td>
  </tr>`).join('');

  return `
    <div class="summary-grid">
      <div class="stat"><div class="val">${offers.length}</div><div class="lbl">Bids</div></div>
      <div class="stat"><div class="val">${r.findings ? r.findings.length : 0}</div><div class="lbl">Findings</div></div>
      <div class="stat"><div class="val">${Math.round((r.confidence||0)*100)}%</div><div class="lbl">Confidence</div></div>
      <div class="stat"><div class="val">${r.requires_human_review ? '⚠️ Yes' : '✅ No'}</div><div class="lbl">Human Review</div></div>
    </div>
    <div class="section-title">Offer Comparison</div>
    <table class="matrix"><thead><tr><th>Vendor</th><th>Price</th><th>Lead Time</th><th>Commission</th><th>Freight</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <div class="section-title">Findings</div>
    ${findings(r.findings)}`;
}

// ── SPEC ──
async function runSpec() {
  spin('spec-spin', true);
  try {
    const r = await api('POST', '/check-submittal', {
      job_id: document.getElementById('spec-job').value.trim(),
      spec_source_id: document.getElementById('spec-sid').value.trim(),
      submittal_source_ids: sids(document.getElementById('sub-sids').value)
    });
    showResult('spec-result', renderSpec(r));
  } catch(e) { showErr('spec-result', String(e)); }
  spin('spec-spin', false);
}

function renderSpec(r) {
  const reqs = r.requirements || [];
  const rows = reqs.map(req => `<tr>
    <td style="font-family:monospace;color:#7dd3fc">${req.req_id}</td>
    <td>${statusTag(req.status)}</td>
    <td>${Math.round((req.confidence||0)*100)}%</td>
    <td style="font-size:12px">${(req.requirement||'').slice(0,60)}</td>
  </tr>`).join('');

  return `
    <div class="summary-grid">
      <div class="stat"><div class="val" style="color:#4ade80">${r.compliant_count||0}</div><div class="lbl">Compliant</div></div>
      <div class="stat"><div class="val" style="color:#f87171">${r.deviation_count||0}</div><div class="lbl">Deviations</div></div>
      <div class="stat"><div class="val" style="color:#a78bfa">${r.missing_count||0}</div><div class="lbl">Missing</div></div>
      <div class="stat"><div class="val">${Math.round((r.confidence||0)*100)}%</div><div class="lbl">Confidence</div></div>
    </div>
    ${r.model_examined ? `<div class="alert alert-ok">📋 Model examined: ${r.model_examined}</div>` : ''}
    <div class="section-title">Requirements Matrix</div>
    <table class="matrix"><thead><tr><th>ID</th><th>Status</th><th>Conf</th><th>Requirement</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <div class="section-title">Findings</div>
    ${findings(r.findings)}`;
}

// ── RISK ──
async function runRisk() {
  spin('risk-spin', true);
  try {
    const r = await api('POST', '/assess-delivery-risk', {
      required_on_site_date: document.getElementById('risk-date').value,
      bid_source_ids: sids(document.getElementById('risk-bids').value),
      po_log_source_ids: sids(document.getElementById('risk-po').value),
      schedule_source_ids: sids(document.getElementById('risk-sched').value)
    });
    showResult('risk-result', renderRisk(r));
  } catch(e) { showErr('risk-result', String(e)); }
  spin('risk-spin', false);
}

function renderRisk(r) {
  const facts = (r.date_facts || []).map(f =>
    `<tr><td>${f.label}</td><td style="color:#e2e8f0">${f.value||'—'}</td><td style="color:#64748b;font-size:11px">${f.basis||''}</td></tr>`
  ).join('');
  const qs = (r.mitigation_questions || []).map(q => `<li style="margin:4px 0;color:#94a3b8">${q}</li>`).join('');

  return `
    <div class="summary-grid">
      <div class="stat"><div class="val">${riskTag(r.risk_level)}</div><div class="lbl">Risk Level</div></div>
      <div class="stat"><div class="val">${Math.round((r.confidence||0)*100)}%</div><div class="lbl">Confidence</div></div>
      <div class="stat"><div class="val">${r.requires_human_review ? '⚠️ Yes' : '✅ No'}</div><div class="lbl">Human Review</div></div>
    </div>
    ${r.risk_level === 'unknown' ? '<div class="alert alert-warn">⚠️ Delivery window cannot be calculated — trigger date missing. Grid-P never invents dates.</div>' : ''}
    ${facts ? `<div class="section-title">Date Facts</div><table class="matrix"><thead><tr><th>Fact</th><th>Value</th><th>Basis</th></tr></thead><tbody>${facts}</tbody></table>` : ''}
    ${(r.risk_drivers||[]).length ? `<div class="section-title">Risk Drivers</div>${(r.risk_drivers).map(d=>`<div class="alert alert-warn">⚠️ ${d}</div>`).join('')}` : ''}
    ${qs ? `<div class="section-title">Mitigation Questions</div><ul style="padding-left:18px">${qs}</ul>` : ''}
    <div class="section-title">Findings</div>${findings(r.findings)}`;
}

// ── PACKAGE ──
async function runPkg() {
  spin('pkg-spin', true);
  document.getElementById('pkg-result').innerHTML = '<div class="alert alert-warn">⏳ Running all three agents + conflict detection...</div>';
  try {
    const r = await api('POST', '/review-package', {
      job_id: document.getElementById('pkg-job').value.trim(),
      goal: document.getElementById('pkg-goal').value.trim(),
      project_name: document.getElementById('pkg-proj').value.trim(),
      package_name: document.getElementById('pkg-pkg').value.trim(),
      required_on_site_date: document.getElementById('pkg-date').value || undefined,
      source_ids: sids(document.getElementById('pkg-sids').value)
    });
    showResult('pkg-result', renderPackage(r));
  } catch(e) { showErr('pkg-result', String(e)); }
  spin('pkg-spin', false);
}

function renderPackage(r) {
  const resultColor = { approved: '#4ade80', needs_clarification: '#fbbf24', rejected: '#f87171' };
  const col = resultColor[r.overall_result] || '#94a3b8';
  const conflicts = (r.conflicts || []).map(c => `
    <div class="conflict-box">
      <strong style="color:#f87171">[${c.field}]</strong> ${c.description}
      ${(c.citations||[]).slice(0,1).map(cit=>`<div class="cite">📎 <em>${cit.source_id}</em> · ${cit.locator||''}</div>`).join('')}
    </div>`).join('');
  const qs = (r.unresolved_questions || []).slice(0, 10).map(q => `<li style="margin:5px 0;color:#94a3b8;font-size:13px">${q}</li>`).join('');
  const allFindings = [
    ...((r.bid_level_result||{}).findings||[]),
    ...((r.spec_check_result||{}).findings||[]),
    ...((r.delivery_risk_result||{}).findings||[])
  ];

  return `
    <div class="summary-grid">
      <div class="stat"><div class="val" style="color:${col}">${(r.overall_result||'').replace('_',' ').toUpperCase()}</div><div class="lbl">Result</div></div>
      <div class="stat"><div class="val">${Math.round((r.package_confidence||0)*100)}%</div><div class="lbl">Confidence</div></div>
      <div class="stat"><div class="val" style="color:#f87171">${(r.conflicts||[]).length}</div><div class="lbl">Conflicts</div></div>
      <div class="stat"><div class="val">${(r.unresolved_questions||[]).length}</div><div class="lbl">Open Questions</div></div>
    </div>
    <div class="alert alert-warn">⚠️ Human decision required. Grid-P never makes award decisions automatically.</div>
    ${conflicts ? `<div class="section-title">Conflicts Detected</div>${conflicts}` : ''}
    ${qs ? `<div class="section-title">Unresolved Questions</div><ul style="padding-left:18px">${qs}</ul>` : ''}
    <div class="section-title">All Findings</div>${findings(allFindings)}`;
}

// ── REGISTER ──
async function runRegister() {
  spin('reg-spin', true);
  try {
    const r = await api('POST', '/register-source', {
      source_id: document.getElementById('reg-sid').value.trim(),
      job_id: document.getElementById('reg-job').value.trim(),
      source_type: document.getElementById('reg-type').value,
      vendor_name: document.getElementById('reg-vendor').value.trim(),
      content: document.getElementById('reg-content').value
    });
    if (r.error) { showErr('reg-result', r.error); }
    else { document.getElementById('reg-result').innerHTML = `<div class="alert alert-ok">✅ Source registered: <strong>${r.source_id}</strong> (${r.source_type})</div>`; }
  } catch(e) { showErr('reg-result', String(e)); }
  spin('reg-spin', false);
}
</script>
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
