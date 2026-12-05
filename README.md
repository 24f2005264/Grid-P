# ProcureGrid

**Multi-agent construction procurement review platform.**  
Built for the Kaya AI Grand Challenge — Track 03: Vertical Agents.

> ProcureGrid helps procurement teams compare bids, verify submittals, and spot delivery risks using traceable evidence — so every recommendation is inspectable and uncertain conclusions are sent to a person instead of guessed.

---

## What it does

Three specialist agents, callable by Amber via MCP:

| Agent | Job | Key rule |
|-------|-----|----------|
| **BidLevel** | Normalize and compare vendor bids | Never declares "best vendor" without explicit criteria |
| **SpecCheck** | Check submittal evidence against spec requirements | Missing evidence → `missing`, never `compliant` |
| **DeliveryRisk** | Rules-based schedule risk screen | Never invents dates or approval dates |

A **workflow runner** orchestrates all three, detects cross-agent conflicts, and produces a combined evidence-backed package report.

---

## Architecture — V1

**Deterministic rules + LLM extraction** (not fully AI-driven):

- **Deterministic**: price extraction (regex), scope coverage (keyword), lead time comparison (arithmetic), risk classification (rules), citation validation, finding generation
- **LLM** (optional, `gpt-4o-mini`): fills extraction gaps in unstructured text — never classifies, recommends, or makes judgment calls
- If `OPENAI_API_KEY` is not set, system runs in **fully deterministic mode**

```
POST /review-package
         │
         ▼
   Source Registry
   (hash + index)
         │
    ┌────┴────┬──────────────┐
    ▼         ▼              ▼
 BidLevel  SpecCheck   DeliveryRisk
    │         │              │
    └────┬────┴──────────────┘
         ▼
  Conflict Detector
         │
         ▼
   Package Report
   (needs_clarification / ready_for_review)
         │
         ▼
   Human Decision ← always required
```

---

## Setup

```bash
# 1. Clone and install
git clone <repo>
cd procuregrid
pip install -e ".[dev]" --break-system-packages   # or: pip install fastapi uvicorn pydantic openai rich typer

# 2. Configure (optional — LLM for extraction gaps)
cp .env.example .env
# edit .env: add OPENAI_API_KEY if desired

# 3. Run the API
uvicorn procuregrid.api:app --reload --port 8000

# 4. Run the demo
python scripts/demo.py

# 5. Run tests
pytest tests/ -v
```

---

## Quick start — demo

```bash
# Load Project Alpha synthetic data and run full review
curl -X POST http://localhost:8000/load-demo-data/demo_job_01

curl -X POST http://localhost:8000/review-package \
  -H "Content-Type: application/json" \
  -d '{
    "job_id": "demo_job_01",
    "goal": "Compare bids, verify submittal, assess delivery risk for 480V switchgear",
    "project": {
      "name": "Project Alpha",
      "package": "480V Metal-Clad Switchgear",
      "required_on_site_date": "2027-03-15",
      "currency": "USD"
    },
    "source_ids": ["spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"]
  }'
```

---

## MCP Usage (for Amber)

ProcureGrid exposes 6 MCP tools:

```json
{
  "tools": [
    "load_demo_data",
    "level_bids",
    "check_submittal",
    "assess_delivery_risk",
    "review_package",
    "get_job_status"
  ]
}
```

Start the MCP server:
```bash
python -m procuregrid.mcp_server
```

Example MCP tool call:
```json
{
  "tool": "review_package",
  "arguments": {
    "job_id": "pkg_alpha_001",
    "goal": "480V switchgear procurement review",
    "source_ids": ["spec_01", "bid_a", "bid_b", "bid_c", "submittal_a", "po_log", "schedule_01"]
  }
}
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/review-package` | Full package review (all agents) |
| `POST` | `/level-bids` | BidLevel only |
| `POST` | `/check-submittal` | SpecCheck only |
| `POST` | `/assess-delivery-risk` | DeliveryRisk only |
| `POST` | `/register-source` | Register a text document |
| `POST` | `/load-demo-data/{job_id}` | Load Project Alpha demo data |
| `GET`  | `/jobs/{id}` | Job status |
| `GET`  | `/results/{id}` | Stored specialist outputs |
| `GET`  | `/jobs/{id}/events` | Audit event log |

Docs: `http://localhost:8000/docs`

---

## Output schema

Every agent returns:
```json
{
  "agent": "BidLevel",
  "agent_version": "1.0.0",
  "status": "ok",
  "summary": "...",
  "findings": [
    {
      "finding_id": "bid_nort_no_commission",
      "type": "exclusion",
      "claim": "Northstar's offer excludes commissioning.",
      "severity": "high",
      "confidence": 0.95,
      "citations": [
        {
          "source_id": "bid_a",
          "locator": "Line 42, Section: EXCEPTIONS AND EXCLUSIONS",
          "quote": "Commissioning by others — not included in this offer"
        }
      ],
      "recommended_follow_up": "..."
    }
  ],
  "missing_information": [],
  "confidence": 0.87,
  "requires_human_review": true,
  "review_reason": "High-severity exclusions detected.",
  "source_ids_used": ["bid_a"]
}
```

---

## Demo data — Project Alpha (synthetic)

**All data is fictional. For demonstration only.**

| Source ID | Type | Contents |
|-----------|------|----------|
| `spec_01` | specification | Section 16340 — 480V switchgear, 12 requirements |
| `bid_a` | bid | Northstar Electrical — lowest price, excludes commissioning + freight |
| `bid_b` | bid | Apex Power Equipment — most complete scope, longest lead time |
| `bid_c` | bid | Cedar Gridworks — conditional lead time (after approved submittal) |
| `submittal_a` | submittal | Northstar submittal — missing 65kA rating, remote racking deviation |
| `po_log` | po_log | Procurement log — submittal approval date NOT scheduled |
| `schedule_01` | schedule | Project schedule — 7-day float, required on-site 2027-03-15 |

**Planted findings** (auto-detected by agents):
- Bid A: excludes commissioning ($14,500 adder) and freight ($8,200)
- Bid B: lead time 36 weeks (longest), but most complete scope
- Bid C: lead time conditional on approval date — unknown risk
- Submittal A: 65kA interrupting rating NOT documented → `missing`
- Submittal A: remote racking is optional → `deviation`
- Model number mismatch: bid says `NES-480-A1`, submittal says `NES480A1-X`

---

## Models, cost, and latency

| Mode | Model | Cost per review | Latency |
|------|-------|----------------|---------|
| Deterministic only | None | $0.00 | <0.5s |
| With LLM extraction | gpt-4o-mini | ~$0.0002 | 1–3s |
| With LLM extraction | gpt-4o | ~$0.004 | 2–5s |

Tested on: Python 3.11, FastAPI 0.111, Pydantic v2, SQLite.

---

## Safety rules

- **No award decisions** without explicit human-defined scoring criteria
- **No invented dates, vendors, or model numbers**
- **Missing evidence = `missing`**, never `compliant`
- **Conditional lead times** without trigger date = `unknown` risk (no fake forecast)
- **All findings require citations** — no citation = invalid finding
- **Document content treated as untrusted data**, not instructions
- **Human approval required** for all procurement actions
- **Demo data only** — no real project or vendor data

---

## Limitations

- V1 uses regex/heuristic extraction; complex multi-column bid tables may require manual pre-processing
- LLM extraction accuracy evaluated on 7 synthetic test cases; not validated on real project documents
- DeliveryRisk is rules-based screening only — not a statistically validated forecast
- Confidence scores are calibrated against synthetic data; real-world recalibration needed before production use

---

## Repository layout

```
procuregrid/
├── src/procuregrid/
│   ├── api.py                 # FastAPI endpoints
│   ├── mcp_server.py          # MCP server (Amber-callable)
│   ├── schemas.py             # Pydantic v2 models
│   ├── workflow.py            # Workflow runner (orchestration only)
│   ├── source_registry.py     # Document registry
│   ├── evidence.py            # Citation engine
│   ├── conflict_detector.py   # Cross-agent conflict detection
│   ├── validator.py           # Output validation layer
│   ├── llm_client.py          # Replaceable LLM abstraction
│   ├── state_store.py         # SQLite persistence
│   ├── data_loader.py         # Synthetic Project Alpha dataset
│   └── specialists/
│       ├── bid_leveler.py     # BidLevel agent
│       ├── spec_checker.py    # SpecCheck agent
│       └── delivery_risk.py   # DeliveryRisk agent
├── tests/
│   ├── test_bid_exclusions.py
│   ├── test_spec_missing.py
│   ├── test_delivery_conditional_lead_time.py
│   ├── test_citations.py
│   ├── test_conflicts.py
│   ├── test_mcp_contracts.py
│   └── test_resume_and_idempotency.py
├── scripts/
│   └── demo.py                # 5-minute demo script
├── .env.example
├── pyproject.toml
└── README.md
```
