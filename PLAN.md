# Meow Meow — Project Plan

Source of truth: [PRD.md](PRD.md) (v1.0). All phases below follow PRD Section 10.

## Current Task: Multi-File Data Ingestion Staging Queue Enhancement

- **Goal:** Add a persistent, disk-backed multi-file staging queue (`core/staging.py`), mapping templates, chunked/streaming preview & cached validation, per-file & batch sequential import with archive verification, and a clean queue UI on the **Data Ingestion** page using `ui/theme.py`.
- **Files:** `core/db.py` (add `pending_uploads`, `mapping_templates`), `core/ingestion.py` (add thin path-based wrapper `ingest_staged_file`), `core/staging.py` (new: staging CRUD, atomic writes, reconcile, streaming preview, cached chunked validation, mapping templates, sequential import), `app.py` (Data Ingestion queue UI), `.gitignore` (`data/pending_uploads/`), `sample_data/error_tests/{malformed.json,missing_values.csv}`, `README.md`, `DEMO.md`, `tests/test_staging.py`, `tests/test_acceptance_ingestion.py`.
- **Reuse & Policy:** Reuse `compute_sha256`, `suggest_mapping`, `validate_records`, `ingest_file`, `list_imports`, and `log_event` unchanged. Keep the existing validation policy: any ERROR row blocks import until fixed; WARNINGS never block.
- **Risks:** `st.file_uploader` object loss on rerun (mitigated via `on_change` callback + rotating uploader key counter in `st.session_state`), 200 MB RAM safety (mitigated via streaming CSV row counting/chunked validation and capped preview reads).
- **Tests:** `tests/test_staging.py` (persistence, disk-only storage, queue + imported dedupe, remove/clear vs failure preservation, independent mappings, mapping-change revalidation, partial Import All failure isolation, hash mismatch rejection, archive-verified deletion, missing-file reconcile) and `tests/test_acceptance_ingestion.py` (8 demo files: 6 valid, 2 flagged, Import All, restart, re-upload dedupe). All 49 existing tests must remain green.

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
  - [x] CSV and JSON ingestion (upload, inspect columns, field mapping, validation, duplicate detection, SHA-256 hash, original file preservation, import history, persistent multi-file staging queue)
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
