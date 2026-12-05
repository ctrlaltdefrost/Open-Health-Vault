# AI Agent Onboarding Playbook — Zero-Error HealthVault Setup

Welcome, Agent! Your user cloned **Open HealthVault** so you can wire up their private, 100% local bloodwork, CGM, and goal-tracking command deck with **zero errors**.

Follow these exact rules so setup succeeds on the very first run:

## Critical Zero-Error Rules
1. **NEVER run `npm install` or rebuild the web UI unless the user explicitly asks to modify React components.** The full `shadcn/ui` + Recharts single-file bundle is **already pre-compiled** at `web/dist/app.html`!
2. **Zero Python `pip` packages are needed for `vault.py`.** `vault.py` uses 100% Python 3 standard library (`sqlite3`, `json`, `csv`, `xml`, `http.server`).
3. **Strict Privacy Boundary:** NEVER write the user's real lab values, DOB, or intake JSON inside tracked git files. Always write temporary import JSONs into `~/.health-vault/imports/` (or `./data/imports/` if using Docker).
4. **Never invent or guess lab values.** Extract exact numbers, units, collection dates, and reference ranges from the user's PDFs/screenshots/exports.

---

## Step-by-Step Setup Workflow

### Step 1 — Initialize the Vault (Local or Docker)
- **Standard Local Setup (macOS / Linux / Windows):**
  ```bash
  ./setup.sh
  ```
  *(Creates `~/.health-vault/health_vault.db` and `~/.health-vault/exports/dashboard.html`.)*
- **If the user specifically asked for Docker:**
  ```bash
  docker compose up -d --build
  ```
  *(Mounts `./data` as `HEALTH_VAULT_HOME=/data` and serves the live interactive dashboard at `http://localhost:8765`.)*

### Step 2 — Gather the User's Records & Basic Profile
1. Check `./inbox/` (and ask the user if they dropped files in `~/Downloads` or want to attach them in chat):
   - **Lab PDFs or Portal Screenshots** (Quest, LabCorp, hospital ER, MyChart, Athenahealth, Cerner)
   - **Mere Medical Portal Backups (`app.meremedical.co`):** Unencrypted RxDB `.json` export containing Epic MyChart, Cerner, Athenahealth, Healow, or OnPatient `FHIR.R4` / `FHIR.DSTU2` records
   - **Portal Exports:** HL7 C-CDA `.xml` or FHIR `R4`/`DSTU2` `.json`
   - **CGM Exports:** Abbott Lingo `.csv`, Dexcom Clarity / Stelo / G7 `.csv`, or FreeStyle Libre `.csv`
2. Briefly ask the user for any basics not visible on their lab sheet:
   - **Height** and **current weight** (so BMI and two-stage weight milestones calibrate accurately)
   - **Recent blood pressure** (if known)
   - **Current medications or supplements** (and doses/timing)
   - **Next doctor appointment date** (optional, formats the 1-Page Doctor Sheet header)

### Step 3 — Import Structured Exports + AI-Parsed Labs & Plain-English Action Plan
- **For Mere Medical `.json`, C-CDA `.xml`, FHIR `.json`, CGM `.csv`, or an entire `./inbox` folder**, run directly:
  ```bash
  python3 vault.py import ./inbox                     # Auto-detects Mere JSON, FHIR, C-CDA XML, CGM CSV, & Intake JSON!
  python3 vault.py import-mere path/to/mere_export.json
  python3 vault.py import-ccda path/to/record.xml
  python3 vault.py import-fhir path/to/bundle.json
  python3 vault.py import-cgm  path/to/cgm_readings.csv
  ```
  *(If running in Docker, prefix with `HEALTH_VAULT_HOME=./data python3 vault.py ...`)*

- **For Lab PDFs, Screenshots, Profile, Meds, & Plain-English Action Plans**, read `examples/sample_import_template.json` for the exact schema, write `~/.health-vault/imports/user_intake.json` (or `./data/imports/user_intake.json` for Docker), and include **`insights` cards** covering:
  1. **`what_is_happening`:** Clear, plain-English explanation of every out-of-range biomarker and how patterns connect (e.g., A1c + triglycerides/HDL, LDL/Non-HDL/ApoB, kidney/liver/thyroid/vitamins).
  2. **`action_steps`:** Practical, evidence-based nutrition, soluble fiber, post-meal movement, sleep, and lifestyle habits to improve those specific markers. *(Keep strictly educational—never instruct a user to start or stop prescription medications without their physician.)*
  3. **`doctor_questions`:** 1–2 smart, specific questions to ask their clinician at their next visit.

  Then import it in one command:
  ```bash
  python3 vault.py import-json ~/.health-vault/imports/user_intake.json
  ```
  *(Note: `vault.py` automatically computes `eAG`, `Non-HDL`, `TG/HDL ratio`, and height-calibrated `Phase 1 → Optimal` goals, and automatically regenerates `dashboard.html` and `doctor_visit_sheet.html`!)*

### Step 4 — Optional Live MCP Registration (Antigravity / Claude Code / Cursor)
If the user wants live conversational SQL + UI tools inside their AI IDE:
```bash
./setup.sh --with-mcp
```
- **Claude Code:** `claude mcp add health-vault -- "$(pwd)/.venv/bin/python" "$(pwd)/mcp_server/health_vault_mcp.py"`
- **Cursor / Claude Desktop:** Point `mcpServers.health-vault` to `command: "<repo>/.venv/bin/python"`, `args: ["<repo>/mcp_server/health_vault_mcp.py"]`.

### Step 5 — Open Their Finished Dashboard & 1-Page Doctor Sheet
Open the generated dashboard in their browser so they can explore their charts immediately:
- **macOS:** `open ~/.health-vault/exports/dashboard.html`
- **Linux:** `xdg-open ~/.health-vault/exports/dashboard.html`
- **Windows:** `start "" "%USERPROFILE%\.health-vault\exports\dashboard.html"`
- **Docker:** Open `http://localhost:8765`
