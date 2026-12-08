# Grid-P — Multi-Agent Construction Procurement Review Platform

> **Kaya AI Grand Challenge 2026 — Track 03 Submission**  
> V1: Deterministic rules + LLM extraction. No fully AI-driven decisions.

Grid-P automates the most time-consuming parts of construction procurement review — comparing vendor bids, checking submittals against specs, and flagging delivery schedule risk — using a multi-agent architecture where every decision is traceable back to a source document.

---

## What it does

A procurement engineer reviewing a switchgear package typically spends days:

1. Reading 3–5 vendor bids and manually building a comparison spreadsheet
2. Cross-checking submittal data sheets line-by-line against the specification
3. Tracking lead times against the project schedule to spot delivery risk

Grid-P runs all three in seconds and returns a structured, evidence-backed report. Every finding includes a quoted citation from the source document — the AI never makes up numbers.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   WorkflowRunner                    │  ← orchestration only
│  routes sources → runs specialists → detects        │
│  conflicts → composes final report                  │
└──────────────┬──────────────┬────────────┬──────────┘
               │              │            │
     ┌─────────▼──┐  ┌────────▼──┐  ┌─────▼──────────┐
     │  BidLevel  │  │ SpecCheck │  │  DeliveryRisk  │
     │   Agent    │  │   Agent   │  │     Agent      │
     └────────────┘  └───────────┘  └────────────────┘
           │                │                │
     Deterministic    Deterministic    Deterministic
     regex + rules    keyword match    date arithmetic
           │                │                │
     LLM optional:   LLM optional:    LLM optional:
     fill text gaps  fill text gaps   (not used V1)
```

**V1 design rule:** LLM is used only to extract text from unstructured clauses. All classifications, flags, and risk levels are deterministic Python rules — never an LLM judgment call.

### The three specialist agents

| Agent | What it does | Input | Output |
|---|---|---|---|
| **BidLevel** | Normalises prices, lead times, exclusions, warranty, and scope across bids | Bid PDFs / DOCX | Levelled offer table with citations |
| **SpecCheck** | Requirement-by-requirement compliance matrix | Spec document + submittal data sheets | `compliant / deviation / missing / unclear` per requirement |
| **DeliveryRisk** | Calculates schedule buffer; classifies risk | Bids + PO log + project schedule | `low / watch / high / unknown` with buffer days |

### Supporting modules

| Module | Role |
|---|---|
| `workflow.py` | Orchestrates the three agents; detects cross-agent conflicts |
| `conflict_detector.py` | Finds contradictions between agents (e.g. model number in bid ≠ submittal) |
| `source_registry.py` | In-memory store of all uploaded document text, keyed by source ID |
| `schemas.py` | Pydantic v2 strict models for all inputs and outputs |
| `state_store.py` | SQLite append-only event log for full audit trail |
| `evidence.py` | Citation helpers — every finding includes `source_id + quoted_text + location` |
| `data_loader.py` | Synthetic Project Alpha demo dataset (fictional 480V switchgear package) |
| `api.py` | Starlette REST API + single-page web UI |
| `mcp_server.py` | MCP server — exposes all tools to Kiro, Cursor, or any MCP client |

---

## Running locally

### Prerequisites

- Python 3.11 or higher
- Windows (PowerShell) or Linux / macOS

### 1. Clone the repo

```powershell
git clone https://github.com/24f2005264/Grid-P.git
cd Grid-P
```

### 2. Install the package

```powershell
cd src
pip install -e .. --no-build-isolation --no-deps
```

> **Note:** `--no-deps` skips downloading dependencies (they're already installed in most Python environments). If you get `ModuleNotFoundError` for a specific package, install it manually: `pip install <package-name>`.

### 3. Start the web server

```powershell
python -m uvicorn procuregrid.api:app --host 127.0.0.1 --port 8000
```

Then open **http://localhost:8000** in your browser.

---

## Using the web UI

The UI has five panels:

### Upload Documents
Drag and drop any **PDF or Word (.docx)** file. Grid-P extracts the text automatically — no copy-pasting needed. Each uploaded file gets a `source_id` you use in the other panels.

### Load Demo Data
Click **Load Demo Data** to load the built-in Project Alpha dataset — a synthetic 480V Metal-Clad Switchgear procurement package with:
- Section 16340 specification
- Three vendor bids (Northstar Electrical, Apex Power Equipment, Cedar Gridworks)  
- Northstar submittal data package
- PO log and project schedule

### Level Bids
Enter the source IDs of the bids you want to compare (comma-separated). Returns a normalised table of prices, lead times, exclusions, warranty, and scope flags across all vendors.

### Check Submittal
Enter the spec source ID and one or more submittal source IDs. Returns a line-by-line compliance matrix — every row is `compliant`, `deviation`, `missing`, `unclear`, or `not_applicable`, with the quoted evidence.

### Full Package Review
Runs all three agents in sequence, detects conflicts between them, and returns a combined report with an overall result: `approved`, `needs_clarification`, or `rejected`.

---

## Using the MCP server (Kiro)

Grid-P exposes all its tools as an MCP server so you can call them directly from Kiro.

### Add to Kiro

Go to **Settings → MCP Servers → Add** and enter:

```json
{
  "mcpServers": {
    "grid-p": {
      "command": "python",
      "args": ["-m", "procuregrid.mcp_server"],
      "cwd": "C:\\path\\to\\Grid-P\\src"
    }
  }
}
```

### Available tools

| Tool | What it does |
|---|---|
| `load_demo_data` | Load Project Alpha synthetic dataset |
| `level_bids` | Compare vendor bids |
| `check_submittal` | Verify submittal against spec |
| `assess_delivery_risk` | Schedule risk screen |
| `review_package` | Full review (all three agents) |
| `get_job_status` | Check job status and metadata |

### Example Kiro prompt

> *"Load the demo data for job alpha-01, then run a full package review using all the demo source IDs. Tell me the overall result and any conflicts."*

Kiro will call `load_demo_data` → `review_package` and return the structured report.

---

## REST API

The web server also exposes a JSON API for integration.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/upload-document` | Upload a PDF or DOCX file |
| `POST` | `/register-source` | Register raw text as a source |
| `POST` | `/load-demo-data/{job_id}` | Load Project Alpha demo |
| `POST` | `/level-bids` | Run BidLevel agent |
| `POST` | `/check-submittal` | Run SpecCheck agent |
| `POST` | `/assess-delivery-risk` | Run DeliveryRisk agent |
| `POST` | `/review-package` | Run full package review |
| `GET` | `/jobs/{job_id}` | Get job metadata |
| `GET` | `/jobs/{job_id}/result` | Get consolidated job result with findings |
| `GET` | `/jobs/{job_id}/events` | Get full audit event log for job |
| `GET` | `/results/{job_id}` | Get raw specialist outputs |

### Quick example

```powershell
# Load demo data
curl -X POST http://localhost:8000/load-demo-data/job-01

# Run full review
curl -X POST http://localhost:8000/review-package `
  -H "Content-Type: application/json" `
  -d '{
    "job_id": "job-01",
    "goal": "Review 480V switchgear bids and Northstar submittal",
    "source_ids": ["spec-16340", "bid-northstar", "bid-apex", "bid-cedar", "sub-northstar"]
  }'
```

---

## Model, cost, and latency

| Component | Model / approach | Per-run cost (est.) | Latency |
|---|---|---|---|
| BidLevel — field extraction | `gpt-4o-mini` (optional) or regex fallback | ~$0.001–0.005 per bid | <1 s |
| SpecCheck — evidence classification | `gpt-4o-mini` (optional) or rule-based | ~$0.001–0.003 per requirement | <1 s |
| DeliveryRisk — date extraction | `gpt-4o-mini` (optional) or regex fallback | ~$0.001 | <1 s |
| All decisions / arithmetic | Python rules — no model | $0 | <0.1 s |
| **Full demo package (7 sources)** | **~$0.01–0.02 total** (LLM on) / **$0** (regex only) | **< 5 s end-to-end** | |

**Model version**: OpenAI `gpt-4o-mini` (2024-07-18 snapshot) for extraction when `OPENAI_API_KEY` is set. The LLM is called only for text-to-JSON extraction — never for decisions.

**Without an API key**: Grid-P falls back to deterministic regex extraction. All 45 tests pass in regex-only mode. LLM improves extraction recall on messy or non-standard documents.

**Limitations**: V1 handles plain-text structured documents well. Scanned PDFs, complex tables, and hand-written submittals may need OCR pre-processing. Historical win-rate and pricing benchmarks are not in scope for V1.

---

## Evaluation metrics — blueprint test coverage

The 45 automated tests cover all 13 blueprint evaluation scenarios:

| Blueprint scenario | Test file | Status |
|---|---|---|
| Bid exclusion detection (commissioning) | `test_bid_exclusions.py` | ✅ Pass |
| Bid exclusion detection (freight) | `test_bid_exclusions.py` | ✅ Pass |
| Lowest-price vendor categorised correctly | `test_bid_exclusions.py` | ✅ Pass |
| Most-complete-scope vendor categorised | `test_bid_exclusions.py` | ✅ Pass |
| Shortest-lead-time vendor categorised | `test_bid_exclusions.py` | ✅ Pass |
| All findings have source citations | `test_bid_exclusions.py` | ✅ Pass |
| Spec compliance: interrupting rating missing | `test_spec_missing.py` | ✅ Pass |
| Spec compliance: remote racking deviation | `test_spec_missing.py` | ✅ Pass |
| Spec compliance: compliant field | `test_spec_missing.py` | ✅ Pass |
| MCP tool contract — load_demo_data | `test_mcp_contracts.py` | ✅ Pass |
| MCP tool contract — level_bids | `test_mcp_contracts.py` | ✅ Pass |
| MCP tool contract — check_submittal | `test_mcp_contracts.py` | ✅ Pass |
| MCP tool contract — review_package | `test_mcp_contracts.py` | ✅ Pass |

Run with:
```bash
python -m pytest -q   # 45 tests, all deterministic (no API key needed)
```

---

## Key design decisions

### Why deterministic rules, not AI decisions?

Construction procurement involves legally binding commitments and audit requirements. A finding like "lead time is 24 weeks" must cite the exact line in the bid document — a probabilistic LLM answer is not acceptable to a project owner or an auditor.

Grid-P uses LLM only for extraction (pulling a number out of unstructured prose). All classification, comparison, and risk logic is explicit Python code that can be read, audited, and explained.

### Why three separate agents?

Each agent has a different evidence type, a different failure mode, and needs to be run by people with different expertise (cost estimator, engineer, scheduler). Keeping them separate means:
- Each can run independently on partial data
- Cross-agent conflicts are detected explicitly (not buried in a combined prompt)
- Each result set can be reviewed by the right person

### Audit trail

Every action is logged to a SQLite event log (`grid_p.db` in the working directory). The log is append-only — no updates, no deletes. This gives a full history of what was checked, when, and what was found.

---

## Project structure

```
Grid-P/
├── src/
│   └── procuregrid/
│       ├── api.py                  # Starlette REST API + web UI
│       ├── mcp_server.py           # MCP server (Kiro / Cursor)
│       ├── workflow.py             # Orchestration
│       ├── conflict_detector.py    # Cross-agent conflict detection
│       ├── schemas.py              # Pydantic v2 models
│       ├── source_registry.py      # Document store
│       ├── state_store.py          # SQLite audit log
│       ├── evidence.py             # Citation helpers
│       ├── data_loader.py          # Synthetic demo dataset
│       ├── llm_client.py           # LLM extraction helpers (optional)
│       └── specialists/
│           ├── bid_leveler.py      # BidLevel agent
│           ├── spec_checker.py     # SpecCheck agent
│           └── delivery_risk.py    # DeliveryRisk agent
├── data/
│   └── project_alpha/          # Shippable demo dataset (all FICTIONAL)
│       ├── manifest.json       # Source manifest with metadata
│       ├── spec_01.txt         # Technical specification
│       ├── bid_a.txt           # Northstar bid (lowest price)
│       ├── bid_b.txt           # Apex bid (most complete scope)
│       ├── bid_c.txt           # Cedar bid (needs clarification)
│       ├── submittal_a.txt     # Northstar shop drawing submittal
│       ├── po_log.txt          # Purchase order log
│       └── schedule_01.txt     # Construction schedule
├── tests/
├── pyproject.toml
└── README.md
```

---

## Demo walkthrough

1. Start the server: `python -m uvicorn procuregrid.api:app --host 127.0.0.1 --port 8000`
2. Open http://localhost:8000
3. Click **Load Demo Data** — loads Project Alpha (synthetic 480V switchgear package)
4. Go to **Full Package Review**, enter job ID `demo`, paste the source IDs from step 3
5. Click **Run Review** — all three agents run in sequence
6. Scroll down to see the levelled bid table, compliance matrix, delivery risk, and any conflicts

The whole review takes under 5 seconds on the demo dataset.

---

## Important notes

- **No award decisions.** Grid-P never recommends a vendor. The output is a structured evidence package for a human procurement engineer to act on.
- **Demo data is fictional.** Project Alpha, Northstar Electrical, Apex Power Equipment, and Cedar Gridworks are all synthetic — created for demonstration purposes only.
- **LLM is optional.** Set `OPENAI_API_KEY` in your environment to enable LLM-assisted text extraction. Without it, Grid-P falls back to regex-only extraction — most fields still populate correctly on well-structured documents.

---

*Built for the Kaya AI Grand Challenge 2026 — Track 03: Vertical Agents for Construction Procurement.*
