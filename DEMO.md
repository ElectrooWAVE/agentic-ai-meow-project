# Meow Meow — Click-by-Click Demo Script

Use this script for a complete end-to-end demonstration using the fictional datasets in `sample_data/`.

**Workflow:** `Import → Validate → Model → Resolve (Isolation Demo) → Explore → Analyse → Investigate with AI → Verify Evidence → Generate Report`

---

### 1. Start the App & Create a Project
- Run: `.\.venv\Scripts\streamlit.exe run app.py`
- On the **Projects** landing page, click **Create new project** (plus icon in the light-grey square).
- Open the project → click **Rename** (e.g., `College Demo Case`) → note the original `created_at` timestamp does not change.
- **What to say:** *"Meow Meow organizes work as Projects → Investigations. Project-level records are shared, while analytical decisions stay isolated per investigation."*

### 2. Create Two Investigations (for the Isolation Demo)
- Click **Create new investigation** twice.
- Rename them **Investigation 1 (Retail)** and **Investigation 2 (Shell)**.
- Click **Open** on **Investigation 1 (Retail)**.
- **What to say:** *"We'll merge duplicate entities in Investigation 1 and verify Investigation 2 stays completely untouched."*

### 3. Import & Validate (`Data Ingestion`)
- Click **Data Ingestion** in the top ribbon (styled with `--mm-ribbon` in `ui/theme.py`; updated from PRD `#2C3E50` by user request).
- Drag or browse **all 6 files in `sample_data/` at once** (`people.csv`, `accounts.csv`, `transactions.csv`, `phones.json`, `devices.json`, `complaints.json`) — optionally include `sample_data/error_tests/malformed.json` and `missing_values.csv` to demonstrate partial failure isolation.
- Expand any queued card to inspect its **Preview**, **Column Mapping**, and **Validation** tabs (each file stays independent; mapping changes trigger revalidation).
- Click **Import All Valid Files** → valid files import sequentially in isolated transactions while flagged files stay in the queue with clear error reasons.
- *(Optional)* Re-upload `accounts.csv` to show duplicate SHA-256 detection (`already imported on <date>`).
- **What to say:** *"Files are staged to disk immediately so browser refreshes never lose your queue. Each file is hashed with SHA-256, validated in chunks, and imported in its own transaction—one bad file never blocks the rest."*

### 4. Model Entities & Relationships (`Overview`)
- On **Data Ingestion**, click **Extract Entities & Relationships from Imported Data**.
- Switch to **Overview** → inspect counts by entity type (`Person: 10`, `Account: 7`, `Phone: 8`, `Device: 5`, `IPAddress: 4`, `Complaint: 4`) and relationship counts.
- Search `R. Sharma` → inspect attributes, relationships, and provenance source records.
- **What to say:** *"Deterministic IDs make re-extraction completely idempotent. Every relationship links directly back to its source record."*

### 5. Resolve Duplicates & Prove Isolation (`Entity Resolution`)
- With **Investigation 1 (Retail)** active, click **Entity Resolution**.
- Show the light-grey suggestion cards for all 3 planted pairs: `R. Sharma ↔ Rahul Sharma`, `A. Verma ↔ Ananya Verma`, `M. Kulkarni ↔ Manoj Kulkarni`.
- Click **Accept** on `R. Sharma ↔ Rahul Sharma` → shows `Rahul Sharma (merged)` in **Active Merges**.
- Switch back to **Projects**, open **Investigation 2 (Shell)**, and check **Entity Resolution** and **Graph Explorer**:
  - `R. Sharma` and `Rahul Sharma` are **still separate** in Investigation 2!
- *(Optional)* Click **Unmerge** in Investigation 1 to show `status='reversed'` restores originals without deleting anything.
- **What to say:** *"Merges are applied as a read-time overlay strictly inside one investigation. Original records are never mutated or deleted."*

### 6. Explore the Graph & 3-Hop Path (`Graph Explorer`)
- Click **Graph Explorer**.
- Open **Path Finder** → select `R. Sharma` → `Neha Kapoor` → click **Find Path**.
- Show the highlighted **3-hop path**: `R. Sharma → ACC-101 → ACC-109 → Neha Kapoor`.
- Toggle **Cross-investigation (project-wide) view** on/off to show the merge overlay vs raw graph.
- Scroll down to **Centrality & Communities** table.
- **What to say:** *"Graph exploration runs on NetworkX with BFS expansion (no arbitrary depth-4 cap) and configurable node/edge limits to stay lightweight on 8 GB RAM."*

### 7. Analyse Anomalies & Cross-Investigation Links (`Intelligence`)
- Click **Intelligence** → **Anomalies** tab → click **Run Anomaly Detection**.
- Highlight the two planted indicators (labeled *"Analytical indicators, not proof"*):
  - `TXN-901` — `4,850,000.00` (extreme MAD outlier)
  - 7 repeated round-amount `50,000.00` transfers (`ACC-103 → ACC-107`)
- Drill down to supporting source records and click **Mark as Reviewed** (note it does NOT create a Verified Finding).
- Open **Cross-Investigation Links** tab → show `Vikram Nair (PER-007)` appearing in both `INV-TAG-RETAIL` and `INV-TAG-SHELL`.
- **What to say:** *"Anomalies are statistical indicators for human review, never automatic accusations."*

### 8. Configure AI & Investigate (`Administration` → `AI Investigator`)
- Go to **Administration → AI Providers** → show API key presence badges (`Configured` / `Missing in .env`, keys never displayed).
- Click **Test Connectivity** and **Run Compatibility Test** (models must pass both single and multi-step tool calling to be marked `agent-compatible`).
- Switch to **AI Investigator** → select an agent-compatible model → click **New Conversation**.
- Ask: *"What connects R. Sharma (PER-001) to Neha Kapoor (PER-009), and are there any cross-investigation entities?"*
- Expand **Tool Trace** to show step-by-step tool execution (`steps / 8`), exact cited IDs, and `ai_hypothesis` label.
- **What to say:** *"The AI agent has zero merge/unmerge tools, is capped at 8 steps, and flags any cited ID that didn't appear in a tool result."*

### 9. Verify Evidence & Notes (`Overview`)
- On **Overview**, select `R. Sharma` → add an **Analyst Note** (`analyst_note` badge — unverified).
- Open **Evidence Viewer** → inspect the linked source record to show exact filename, row ref, SHA-256, and import timestamp.

### 10. Promote a Finding & Export 15-Section Report (`Intelligence → Findings & Reports`)
- Under **Findings & Reports**, review any `AI Hypothesis` → click **Promote to Verified Finding** (requires supporting IDs).
- Click **Generate Report (Markdown + DOCX)** → download `.md` or `.docx`.
- Show **Section 7 (Verified Findings)** vs **Section 13 (AI Hypotheses)** are strictly separated, with **Section 14 (Limitations and Uncertainty)**.
- Finish on **Administration → Audit Log** showing every action filtered by investigation, event type, analyst, entity, and date range.
- **What to say:** *"Every step from raw file import to final DOCX brief is traceable back to its source record and audited."*
