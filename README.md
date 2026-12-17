# Meow Meow

AI-assisted investigative intelligence platform (college project, Palantir-style).
Transform disconnected CSV/JSON datasets into connected entities, relationships, graph analytics, explainable anomaly indicators, and evidence-referenced investigative reports.

## Architecture Overview

- **Presentation Layer (`app.py`):** Streamlit web application with deep ink slate top navigation ribbon (`--mm-ribbon` in `ui/theme.py`; updated from PRD `#2C3E50` by user request), white workspace, sharp-cornered controls, and 8 views (`Projects`, `Overview`, `Data Ingestion`, `Entity Resolution`, `Graph Explorer`, `Intelligence`, `AI Investigator`, `Administration`).
- **Application Layer (`core/`):**
  - `db.py` — SQLite (WAL mode, foreign keys ON), all 13 PRD 9.3 tables + AI config/compat/usage tables
  - `projects.py`, `investigations.py` — Hierarchical project → investigation management with immutable timestamps
  - `ingestion.py`, `staging.py` — Persistent disk-backed multi-file staging queue (`data/pending_uploads/`), streaming preview, chunked cached validation, mapping templates, sequential per-file transactional CSV/JSON import, SHA-256 deduplication, and raw file archival under `data/uploads/`
  - `entities.py`, `relationships.py` — Deterministic entity IDs (`sha1(type:key)[:16]`), idempotent upserts, `imported` vs `inferred` links
  - `resolution.py` — Blocked RapidFuzz + attribute matching, light-grey cards, investigation-scoped merges/unmerges (`status='reversed'`)
  - `graph.py` — NetworkX `MultiDiGraph`, BFS `neighbors` (no depth-4 cap), shortest/simple paths, communities, centrality (with sampling), configurable 300/1000 limits, Plotly rendering
  - `anomalies.py` — Robust MAD z-score, IsolationForest, repeated/round transfers, temporal bursts, network degree & cross-investigation shared entities (indicators, not proof)
  - `provenance.py` — Source record lookups, analyst notes, explicit hypothesis→Verified Finding promotion, transformation history, unified evidence viewer
  - `reports.py` — 15-section structured investigative reports (PRD 6.13) exported to Markdown & DOCX
  - `audit.py` — Append-only project-wide audit trail with multi-criteria filters
- **Intelligence Layer (`ai/`):**
  - `providers.py` — Single OpenAI-compatible REST wrapper for Groq, Google Gemini, and OpenRouter (env keys only, backoff retries, fallback order, secret scrubbing)
  - `compat_test.py` — Plain, single tool-call, and multi-step tool-call compatibility gating (`agent-compatible`)
  - `tools.py` — 10 JSON-schema tools (read-only except `save_finding` as `ai_hypothesis` and `generate_report`; zero merge/unmerge tools)
  - `agent.py` — Bounded 8-step tool-calling loop with unverified-ID detection and per-investigation chat persistence

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

## `.env` Configuration

Edit `.env` (gitignored — never commit or share):

```env
AI_PROVIDER=groq
GROQ_API_KEY=your_groq_key
GROQ_MODEL=llama-3.3-70b-versatile
GEMINI_API_KEY=your_gemini_key
GEMINI_MODEL=gemini-2.5-flash
OPENROUTER_API_KEY=your_openrouter_key
OPENROUTER_MODEL=meta-llama/llama-3.3-70b-instruct:free
DATABASE_PATH=data/meow_meow.db
```

## How to Run

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

## How to Run Tests & Benchmarks

```powershell
# Full pytest suite
.\.venv\Scripts\python.exe -m pytest -v

# AI 10-question evaluation harness -> eval_results.md
.\.venv\Scripts\python.exe tests/run_ai_eval.py --mode mock

# Performance benchmark (1k / 10k / 50k records) -> perf_results.md
.\.venv\Scripts\python.exe tests/run_perf.py
```

See [DEMO.md](DEMO.md) for a click-by-click walkthrough, [eval_results.md](eval_results.md) for AI eval output, and [perf_results.md](perf_results.md) for benchmark results.

## Scope and Limitations

- **Analytical Provenance Only:** Meow Meow records source filenames, row references, import timestamps, SHA-256 hashes, and transformation logs for analytical traceability. It is **not** a legally certified chain-of-custody or forensic evidence management system.
- **No Authentication:** The initial version has no user accounts, login, or role-based access control. It must **not** be used with sensitive real-world investigative records in shared or publicly accessible deployments.
- **Indicators, Not Proof:** Anomaly detection flags statistical and structural indicators only; anomalies do not prove fraud or criminal activity.
- **Human-in-the-Loop AI:** The AI Investigator cannot merge or unmerge entities and cannot verify its own hypotheses. All AI outputs are labeled `ai_hypothesis` until an analyst explicitly promotes them with supporting IDs.
- **Synthetic Demo Data:** All files under `sample_data/` are completely fictional.
