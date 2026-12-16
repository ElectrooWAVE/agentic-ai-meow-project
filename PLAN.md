# Meow Meow — Project Plan

Source of truth: [PRD.md](PRD.md) (v1.0). All phases below follow PRD Section 10.

## Current Task: Phase 6 — Validation, Evaluation, Performance, Polish & Documentation

- **Goal:** Build `tests/ai_eval.json` + `tests/run_ai_eval.py` (`eval_results.md`), `tests/run_perf.py` (`perf_results.md` at 1k/10k/50k records), add top-level error boundary & UI polish in `app.py`, finalize `README.md` with Scope & Limitations, write `DEMO.md` click-by-click script with isolation demo, and run the full pytest suite + end-to-end demo flow against `sample_data/`.
- **Files:** `tests/ai_eval.json`, `tests/run_ai_eval.py`, `tests/run_perf.py`, `eval_results.md`, `perf_results.md`, `app.py`, `README.md`, `DEMO.md`, `tests/test_e2e_demo.py`.
- **Risks:** Sandbox has no network so `run_ai_eval.py` should default cleanly to mock mode when unreachable/forced; 50k CSV import speed on SQLite should use single-transaction batching.
- **Tests:** Full `pytest -v` including `tests/test_e2e_demo.py` verifying the complete Import → Validate → Model → Resolve (with isolation) → Explore → Analyse → Investigate with AI → Verify Evidence → Generate Report flow.

---

## Development Phases (PRD Section 10)

- [x] **Phase 0 — Project Scaffold & Environment Setup**
  - Create folder structure and empty module files with docstrings
  - Create `requirements.txt`, `.gitignore`, `.env.example`, `README.md`, `PLAN.md`, `DECISIONS.md`
  - Install dependencies in `.venv`
  - Confirm `streamlit run app.py` shows a blank page titled `"Meow Meow"`
  - Reconcile `PLAN.md`, `DECISIONS.md`, and `.env.example` with `PRD.md`

- [x] **Phase 1 — Core Application** *(Priority: Essential)*
  - [x] Projects (landing page, card grid, plus icon in light-grey square labelled "Create new project", rename preserving timestamp)
  - [x] Investigations (multiple per project, cards, rename preserving timestamp, isolated context)
  - [x] Database persistence (SQLite WAL mode: projects, investigations, source files, source records, entities, relationships, merges, notes, conversations, messages, findings, reports, audit events)
  - [x] CSV and JSON ingestion (upload, inspect columns, field mapping, validation, duplicate detection, SHA-256 hash, original file preservation, import history)
  - [x] Entity creation (unique IDs, configured attributes, normalized types)
  - [x] Relationship creation (unique ID, source/target, type, direction, supporting records, timestamps, provenance)
  - [x] Basic provenance (source filename, record ID, row reference, import timestamp, analyst label, SHA-256 hash)

- [x] **Phase 2 — Investigation and Graph Intelligence**
  - [x] Entity resolution (RapidFuzz duplicate suggestions, matching attributes, score/rationale, light-grey cards, accept/reject)
  - [x] Investigation-specific merges (merged entity ID, display name, member entity refs, provenance preserved, no global mutation)
  - [x] Unmerging (reversible without deleting original records)
  - [x] Graph Explorer (interactive Plotly graph, node/edge details, expand neighbors, search, configurable node/edge limits, no fixed depth-4 limit)
  - [x] Path analysis (shortest path, connected entities, connected components)
  - [x] Graph filters (entity type, relationship type, direction: incoming/outgoing/both)
  - [x] Community detection (NetworkX)
  - [x] Centrality (degree, betweenness, closeness)

- [x] **Phase 3 — Analytical Intelligence**
  - [x] Transaction anomaly detection (unusually large amounts, unusual frequencies, repeated transfers, unusual chains)
  - [x] Frequency analysis
  - [x] Temporal analysis (unusual activity periods, sudden spikes, unusual sequences)
  - [x] Behavioural deviations (deviations from historical patterns, activity shifts)
  - [x] Network anomaly detection (unusual connectivity, high degree, entities across multiple investigations)
  - [x] Cross-investigation analysis (shared-entity discovery across investigations)

- [x] **Phase 4 — AI Investigator**
  - [x] Provider configuration (Groq, Google Gemini, OpenRouter; separate keys, model selection, manual switching, fallback, usage/error tracking)
  - [x] Tool-calling compatibility tests (connectivity, text response, single tool call, multi-step tool execution)
  - [x] Multi-step agent (plan, select tools, execute, inspect, adapt, cite source/relationship IDs, never invent records, no autonomous merge/unmerge)
  - [x] Project-wide data exploration
  - [x] Cross-investigation discovery (distinguish selected vs. other investigation records)
  - [x] Investigation-specific chat history (plus all-project conversations view)
  - [x] Analyst-note retrieval (distinguish Source Evidence, Analyst Note, AI Hypothesis, Verified Finding)

- [x] **Phase 5 — Evidence and Reporting**
  - [x] Enhanced provenance (full transformation history on relationships and findings)
  - [x] Evidence viewer (inspect original source records from references)
  - [x] Transformation history
  - [x] Evidence-backed findings (supporting entity/relationship/source IDs, uncertainty/limitations)
  - [x] Report generation (15-section structured report per PRD section 6.13)
  - [x] Export functionality (`.docx` via `python-docx`)
  - [x] Project-wide audit logs (all logged activities, filters by investigation, activity type, entity, analyst label, date range)

- [x] **Phase 6 — Validation and Deployment**
  - [x] Functional testing (controlled datasets with known entities, duplicates, anomalies, cross-investigation links)
  - [x] Performance testing (import duration, DB queries, graph traversal, memory on 8 GB RAM, AI latency)
  - [x] AI reliability testing (entity/relationship/path/cross-investigation accuracy, tool selection, citation accuracy, unsupported claims)
  - [x] Error handling (malformed files, provider failures, empty states)
  - [x] UI refinement (Meow Meow branding, `--mm-ribbon` top nav ribbon updated from PRD `#2C3E50` by user request, white working area, sharp-cornered controls, minimal clutter)
  - [x] Local deployment validation (Windows)
  - [x] Cloud deployment evaluation
