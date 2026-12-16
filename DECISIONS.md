# Design & Engineering Decisions

Log of ambiguities resolved by picking the simplest practical option.

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-15 | Reconciled scaffold with `PRD.md` (v1.0) | `PRD.md` was initially absent during the first scaffold pass and is now present in the workspace. Read in full (1,091 lines). Updated `PLAN.md` to match all 6 phases from PRD section 10 and updated `.env.example` to cover Groq, Google Gemini, and OpenRouter (PRD section 6.12). |
| 2026-12-15 | Use installed Python 3.14.7 for `.venv` | Python 3.11 is not installed on this machine (`py -0p` shows only 3.14.7). Unpinned `requirements.txt` lets pip pick compatible prebuilt wheels; all packages installed cleanly. Revisit if any runtime issue appears on 3.14. |
| 2026-12-15 | Keep `.env` gitignored with placeholder `.env.example` | Per PRD section 6.12 and 8.5, API keys are stored per-provider in `.env` and never committed or logged. |
| 2026-12-15 | Include minimal `tests/test_smoke.py` | Verifies `app.py` exists and all empty scaffold modules import cleanly without building any features yet. |
| 2026-12-15 | Add `.gitkeep` in empty directories (`pages/`, `data/`, `sample_data/`) | Ensures empty directories are preserved in git. |
| 2026-12-15 | Deterministic entity IDs use `sha1(type:normalized_key)[:16]` | Matches exact spec for idempotent upsert across re-imports; stub entities created by foreign references (e.g., `owner_person_id`) are enriched when their primary record is extracted. |
| 2026-12-15 | Store rejected resolution suggestions in `investigation_entity_merges` with `status='rejected'` | Keeps per-investigation rejection state in the existing PRD 9.3 table (`merged_entity_id='rej:<min_id>:<max_id>'`, `member_entity_id=<min_id>`, `display_name=<max_id>`) without adding extra schema tables. |
| 2026-12-15 | Use `nx.MultiDiGraph` for graph representation and simple undirected projection for community/centrality metrics | Preserves parallel transfer edges (e.g., burst anomalies) while keeping NetworkX community detection and centrality well-defined. Self-loops created by merging two linked members are omitted from the graph view. |
| 2026-12-15 | OpenAI-compatible REST endpoints verified via official docs (using `requests`) | Groq: `https://api.groq.com/openai/v1`, Google Gemini: `https://generativelanguage.googleapis.com/v1beta/openai`, OpenRouter: `https://openrouter.ai/api/v1`. All three support OpenAI-style `tools`, `tool_choice`, `tool_calls`, and `role="tool"` multi-turn messages via Bearer auth. Using `requests` avoids adding extra SDK dependencies and keeps mocked HTTP testing clean. |
