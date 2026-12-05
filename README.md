# Open HealthVault

A **100% private, local-first personal bloodwork, CGM, and health-goal command deck** designed to be set up automatically by your AI agent (**Claude Code, Antigravity, Cursor, Codex**) or **Docker**—with **zero cloud accounts, zero subscriptions, and zero medical data ever leaving your computer**.

## Live Demo Preview *(100% Synthetic Sample Data — "Alex Rivera")*

### 1. Command Deck — Biomarker Trajectories & Two-Stage Targets
![Command Deck Overview](assets/screenshots/01-overview-charts.png)

### 2. Plain-English "What's Going On" & Action Plan
![Plain-English Action Plan](assets/screenshots/02-action-plan.png)

### 3. Universal CGM Analytics (Abbott Lingo · Dexcom Stelo/G7 · FreeStyle Libre)
![CGM 24-Hour AGP & Trends](assets/screenshots/03-cgm-analytics.png)

### 4. 1-Page Printable Doctor Visit Handout
![1-Page Doctor Visit Sheet](assets/screenshots/04-doctor-sheet.png)

---

## What You Get
- **Interactive `shadcn/ui` + Recharts Dashboard (`dashboard.html`):**
  - **What's Going On & Action Plan:** Plain-English breakdown of your biomarkers, how they connect, practical nutrition/habit steps to improve them, and smart questions for your doctor.
  - **Charts & Two-Stage Targets:** Visualizes Glucose/`eAG`, Lipid Panel (`LDL`, `Non-HDL`, `Triglycerides`, `HDL`, `ApoB`), Weight milestones (`Phase 1` → `Optimal`), and Blood Pressure against clinical targets.
  - **Universal CGM Analytics:** Drop in **Abbott Lingo**, **Dexcom Stelo / G7 (Clarity)**, or **FreeStyle Libre** `.csv` exports for 24-hour AGP clock curves, `GMI`, Time-in-Range (`70–180` & `70–140`), and fingerstick offset calibration.
  - **1-Click Patient Portal Sync ([Mere Medical](https://github.com/cfu288/mere-medical) + FHIR / C-CDA):** Pull years of labs, vitals, meds, allergies, and visits from **Epic MyChart**, **Oracle Health (Cerner)**, **athenahealth**, **Healow**, and **OnPatient** via Mere Medical's local browser sync and import the JSON backup in one command.
  - **75+ Normalized Biomarkers:** Automatically unifies Quest, LabCorp, hospital ER, HL7 C-CDA `.xml`, and FHIR `R4`/`DSTU2` `.json` lab names, LOINC codes, and metric/imperial units.
- **1-Page Printable Doctor Visit Sheet (`doctor_visit_sheet.html`):** Clean 8.5×11" single-page PDF/printout comparing prior vs. current labs, active meds/supplements, CGM stats, and visit questions.

---

## Syncing Patient Portals with Mere Medical (MyChart · Cerner · Athena · Healow)

Want to pull years of hospital and clinic records automatically without registering developer API keys? Pair Open HealthVault with **[Mere Medical](https://github.com/cfu288/mere-medical)** (`MIT`):

1. Open **[app.meremedical.co](https://app.meremedical.co)** in Chrome *(100% client-side IndexedDB—no medical records are stored on a cloud server)*.
2. Connect your **Epic MyChart**, **Oracle Health / Cerner**, **athenahealth**, **Healow**, or **OnPatient** portals.
3. Go to **Settings → Export Data** to download your unencrypted `.json` backup, drop it into `./inbox/` (or pass its path), and run:
   ```bash
   python3 vault.py import-mere ~/Downloads/mere_backup.json
   # Or auto-import every file (.json Mere/FHIR/Intake, .xml C-CDA, .csv CGM) inside ./inbox:
   python3 vault.py import ./inbox
   ```
4. `vault.py` automatically extracts and normalizes your **LOINC biomarkers**, **clinic vitals** (`kg`/`cm` auto-converted to `lbs`/`in` + merged per visit), **active prescriptions**, **allergies**, and **encounters**, computes `eAG` / `Non-HDL` / `TG:HDL`, and refreshes `dashboard.html` + `doctor_visit_sheet.html`!
   *(Self-hosting Mere? Run `docker compose --profile mere up -d` with your own OAuth `CLIENT_ID`s.)*

---

## Quickest Way to Set Up (Copy & Paste to Your AI Agent)

Paste this single prompt into **Claude Code, Antigravity, Cursor, or Codex** along with your lab PDFs or screenshots:

> **Prompt:**
> *"Clone `https://github.com/ctrlaltdefrost/Open-Health-Vault.git`, read `AGENTS.md`, and set up my private local HealthVault using my lab results. Ask me for my height, weight, and current medications/supplements, then build my dashboard, plain-English action plan, and 1-page doctor sheet."*

*(Both `AGENTS.md` and `CLAUDE.md` are included in the repo root, and the `shadcn/ui` + Recharts UI bundle is pre-compiled—so your AI only needs Python 3 with zero `npm` or build errors!)*

---

## Manual / Docker Quickstart

### Option A: Local Python 3 (macOS / Linux / Windows — Zero Dependencies)
```bash
git clone https://github.com/ctrlaltdefrost/Open-Health-Vault.git
cd Open-Health-Vault
./setup.sh --demo   # Preview with synthetic sample data (or run ./setup.sh for a blank vault)
```
Then open `~/.health-vault/exports/dashboard.html` in your browser.

### Option B: Docker (`http://localhost:8765`)
```bash
git clone https://github.com/ctrlaltdefrost/Open-Health-Vault.git
cd Open-Health-Vault
docker compose up -d --build
```
Open **http://localhost:8765** in your browser. Drop lab files into `./inbox/` and ask your AI agent to import them into `./data/health_vault.db`.

---

## Privacy & Medical Disclaimer
- **100% Local Data:** `.gitignore` and `.githooks/pre-commit` block all `.db`, `.csv`, `.xml`, `.pdf`, image, and `inbox/` files from ever being committed to Git.
- **Educational Use Only:** Open HealthVault is a personal record organizer and visit-preparation visualizer, not a medical device or substitute for professional medical advice. Always consult your physician before changing medications, supplements, or treatment plans.
