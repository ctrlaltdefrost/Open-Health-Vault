#!/usr/bin/env python3
"""Open HealthVault FastMCP Server & Interactive MCP App.

Works across Antigravity (inline & side-pane MCP App), Claude Code, Claude Desktop, and Cursor.
Reads/writes strictly to `$HEALTH_VAULT_HOME/health_vault.db` (default `~/.health-vault`).
"""
from __future__ import annotations

import importlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import mcp.types as mt
from fastmcp import FastMCP
from fastmcp.tools.tool import ToolResult

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import vault  # noqa: E402


def _vault():
    return importlib.reload(vault)


APP_HTML_PATH = Path(
    os.environ.get("HEALTH_VAULT_APP_HTML", str(REPO_ROOT / "web" / "dist" / "app.html"))
)
APP_URI = "ui://health-vault/app.html"

mcp = FastMCP("health-vault")

PANE_META = {
    "ui": {"resourceUri": APP_URI, "visibility": ["model", "app"]},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "HealthVault"},
            {"type": "global", "title": "HealthVault"},
        ]
    },
}
INLINE_META = {"ui": {"resourceUri": APP_URI, "visibility": ["model", "app"]}}
SHARED_META = {"ui": {"visibility": ["model", "app"]}}

ALLOWED_SQL_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}


def _ro_authorizer(action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
    return sqlite3.SQLITE_OK if action in ALLOWED_SQL_ACTIONS else sqlite3.SQLITE_DENY


def _md_table(cols: list[str], rows: list[dict[str, Any]], max_rows: int = 40) -> str:
    if not cols:
        return "_No columns_"
    if not rows:
        return "_0 rows_"
    head = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    body = []
    for r in rows[:max_rows]:
        vals = [str(r.get(c, "") if r.get(c) is not None else "—").replace("|", "\\|").replace("\n", " ") for c in cols]
        body.append("| " + " | ".join(vals) + " |")
    return "\n".join([head, sep, *body])


@mcp.resource(
    APP_URI,
    name="HealthVault Personal Biomarker & CGM Command Deck",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def health_vault_app_html() -> str:
    return APP_HTML_PATH.read_text(encoding="utf-8")


@mcp.tool(
    name="open_health_vault",
    title="Open HealthVault",
    description=(
        "Open or refresh the user's private local HealthVault dashboard (`overview`, `insights`, `cgm`, "
        "`goals`, `labs`, `regimen`, `timeline`, or `doctor_sheet`)."
    ),
    meta=PANE_META,
)
def open_health_vault(tab: str = "overview") -> ToolResult:
    v = _vault()
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    paths = {
        "dashboard": str(v.EXPORTS_DIR / "dashboard.html"),
        "doctor_sheet": str(v.EXPORTS_DIR / "doctor_visit_sheet.html"),
    }
    valid_tabs = ("overview", "insights", "cgm", "goals", "labs", "regimen", "timeline", "doctor_sheet")
    valid_tab = tab if tab in valid_tabs else "overview"
    k = snap["kpis"]
    lv = k.get("latestVital") or {}
    summary = (
        f"### HealthVault Snapshot ({snap['generatedAt']})\n"
        f"- **Profile:** `{(snap.get('profile') or {}).get('full_name', 'Local User')}`\n"
        f"- **HbA1c:** `{(k.get('hba1c') or {}).get('latest_value_text', '—')}` · "
        f"LDL `{(k.get('ldl_c') or {}).get('latest_value_text', '—')}` · "
        f"BP `{lv.get('bp_display', '—')}`\n"
        f"- **Total Stored Labs:** `{len(snap['allLabs'])}` · **Insights:** `{len(snap['insights'])}`\n"
        f"- **Standalone Dashboard:** `{paths['dashboard']}`\n"
        f"- **1-Page Doctor Sheet:** `{paths['doctor_sheet']}`"
    )
    return ToolResult(
        content=[mt.TextContent(type="text", text=summary)],
        structured_content={"mode": "dashboard", "activeTab": valid_tab, "snapshot": snap, "exports": paths},
    )


@mcp.tool(
    name="query_health_vault",
    title="Query HealthVault SQL",
    description=(
        "Execute a grounded read-only SQL SELECT/WITH query against the local HealthVault SQLite database. "
        "Semantic views: `v_latest_labs`, `v_lab_trends`, `v_vitals_history`, `v_active_regimen`, "
        "`v_upcoming_appointments`, `v_encounter_timeline`, `v_goal_progress`, `v_cgm_daily`, plus `clinical_insights`."
    ),
    meta=INLINE_META,
)
def query_health_vault(sql: str, title: str = "HealthVault Query") -> ToolResult:
    cleaned = sql.strip().rstrip(";")
    if not cleaned.lower().startswith(("select", "with")):
        err = "Only read-only SELECT or WITH queries are allowed."
        return ToolResult(content=[mt.TextContent(type="text", text=err)], structured_content={"mode": "error", "error": err})
    v = _vault()
    conn = v.connect_db(read_only=True)
    conn.set_authorizer(_ro_authorizer)
    deadline = time.monotonic() + 3.0
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 2000)
    try:
        cur = conn.execute(cleaned)
        cols = [d[0] for d in (cur.description or [])]
        rows = [{cols[i]: r[i] for i in range(len(cols))} for r in cur.fetchmany(250)]
    except Exception as exc:
        conn.close()
        err = f"SQL error: {exc}"
        return ToolResult(content=[mt.TextContent(type="text", text=err)], structured_content={"mode": "error", "error": err})
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"### {title} ({len(rows)} rows)\n\n{_md_table(cols, rows)}")],
        structured_content={"mode": "query", "title": title, "sql": cleaned, "columns": cols, "rows": rows},
    )


@mcp.tool(
    name="log_health_update",
    title="Save Profile, Labs, Vitals, Medications, or Plain-English Insights",
    description=(
        "Save structured patient profile, labs, vitals, medications, appointments, goals, or plain-English "
        "`insights` (`[{category, severity, title, what_is_happening, action_steps, doctor_questions}]`) "
        "into HealthVault and regenerate the Dashboard and 1-Page Printable Doctor Sheet."
    ),
    meta=INLINE_META,
)
def log_health_update(
    facility: str = "Lab / Portal Import",
    profile: dict[str, Any] | None = None,
    labs: list[dict[str, Any]] | None = None,
    vitals: list[dict[str, Any]] | None = None,
    medications: list[dict[str, Any]] | None = None,
    appointments: list[dict[str, Any]] | None = None,
    goals: list[dict[str, Any]] | None = None,
    insights: list[dict[str, Any]] | None = None,
) -> ToolResult:
    v = _vault()
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    payload = {
        "facility": facility,
        "source_system": "mcp_log_health_update",
        "profile": profile or {},
        "labs": labs or [],
        "vitals": vitals or [],
        "medications": medications or [],
        "appointments": appointments or [],
        "goals": goals or [],
        "insights": insights or [],
    }
    tmp = v.IMPORTS_DIR / f"mcp_import_{int(time.time())}.json"
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    v._safe_chmod(tmp, 0o600)
    counts = v.import_structured_json(conn, tmp)
    paths = v.render_exports(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"Saved HealthVault update ({counts}) -> `{paths['dashboard']}`")],
        structured_content={"ok": True, "mode": "dashboard", "activeTab": "insights" if insights else "overview", "snapshot": snap, "exports": paths},
    )


@mcp.tool(
    name="import_portal_records",
    title="Import Mere Medical JSON, FHIR Bundle, C-CDA XML, Structured JSON, or CGM CSV",
    description=(
        "Import a local `.json` (Mere Medical backup from app.meremedical.co, FHIR R4/DSTU2 Bundle, or structured JSON), "
        "`.xml` (HL7 C-CDA), or `.csv` (Lingo / Dexcom / Libre CGM) file or folder into HealthVault."
    ),
    meta=INLINE_META,
)
def import_portal_records(file_path: str, format: str = "auto") -> ToolResult:
    v = _vault()
    p = Path(file_path).expanduser().resolve()
    if not p.exists():
        err = f"File not found: {p}"
        return ToolResult(content=[mt.TextContent(type="text", text=err)], structured_content={"ok": False, "error": err})
    fmt = format.lower().strip()
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    try:
        if p.is_dir():
            fmt = "folder"
            added: Any = v.import_any_path(conn, p)
        else:
            if fmt == "auto":
                if p.suffix.lower() == ".xml":
                    fmt = "ccda"
                elif p.suffix.lower() == ".csv":
                    fmt = "cgm"
                else:
                    sample = json.loads(p.read_text(encoding="utf-8"))
                    if v.is_mere_export(sample):
                        fmt = "mere"
                    elif v.is_fhir_payload(sample):
                        fmt = "fhir"
                    else:
                        fmt = "json"
            if fmt == "ccda":
                added = v.import_ccda_xml(conn, p)
            elif fmt in ("cgm", "lingo_csv"):
                added = v.import_cgm_csv(conn, p)
            elif fmt in ("mere", "fhir"):
                added = v.import_mere_or_fhir(conn, p)
            else:
                added = v.import_structured_json(conn, p)
    except Exception as exc:
        conn.close()
        err = str(exc)
        return ToolResult(content=[mt.TextContent(type="text", text=f"Import error: {err}")], structured_content={"ok": False, "error": err})
    paths = v.render_exports(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"Imported `{p.name}` (`{fmt}`): `{added}` -> `{paths['dashboard']}`")],
        structured_content={"ok": True, "mode": "dashboard", "activeTab": "cgm" if fmt == "cgm" else "overview", "snapshot": snap, "exports": paths},
    )


@mcp.tool(
    name="update_health_goal",
    title="Update HealthVault Goal Target",
    description="Update Phase 1 and/or Optimal target values for any tracked HealthVault metric.",
    meta=SHARED_META,
)
def update_health_goal(metric_code: str, phase1_target: float | None = None, optimal_target: float | None = None, target_date: str | None = None) -> ToolResult:
    v = _vault()
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    ok = v.update_goal_target(conn, metric_code, phase1_target, optimal_target, target_date)
    paths = v.render_exports(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"Updated goal `{metric_code}`.")],
        structured_content={"ok": ok, "mode": "dashboard", "activeTab": "goals", "snapshot": snap, "exports": paths},
    )


@mcp.tool(
    name="log_quick_reading",
    title="Log Weight, BP, or Fingerstick Reading",
    description="Quickly log body weight (lbs), blood pressure (systolic/diastolic), or fingerstick glucose (mg/dL).",
    meta=SHARED_META,
)
def log_quick_reading(
    weight_lbs: float | None = None,
    systolic_mmhg: int | None = None,
    diastolic_mmhg: int | None = None,
    glucose_mgdl: float | None = None,
    note: str = "Logged in HealthVault",
) -> ToolResult:
    from datetime import datetime as _dt
    v = _vault()
    now_iso = _dt.now().isoformat(timespec="seconds")
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    prof = dict(conn.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone() or {})
    h_in = float(prof.get("height_inches") or 70.0)
    if weight_lbs is not None or systolic_mmhg is not None:
        bmi = round((weight_lbs / (h_in * h_in)) * 703.0, 1) if weight_lbs else None
        conn.execute(
            "INSERT INTO vitals (vital_id, recorded_at, facility, systolic_mmhg, diastolic_mmhg, weight_lbs, weight_note, height_in, bmi, notes) VALUES (?, ?, 'Self Check-In', ?, ?, ?, ?, ?, ?, ?)",
            (f"vit_{int(time.time())}", now_iso, systolic_mmhg, diastolic_mmhg, weight_lbs, f"{weight_lbs:g} lbs" if weight_lbs else None, h_in, bmi, note),
        )
    if glucose_mgdl is not None:
        v.upsert_lab(
            conn,
            collected_at=now_iso,
            collected_date=now_iso[:10],
            encounter_id=None,
            facility="Home Glucometer",
            panel_name="Home Glycemic Check",
            raw_name="Glucose",
            value_text=f"{glucose_mgdl:g} mg/dL",
            value_num=float(glucose_mgdl),
            unit="mg/dL",
            ref_range_text="70 - 115 mg/dL",
            flag="High" if glucose_mgdl > 125 else ("Low" if glucose_mgdl < 70 else "Normal"),
            notes=note,
            explicit_code="glucose",
        )
    v.auto_seed_goals(conn)
    conn.commit()
    paths = v.render_exports(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"Logged check-in ({now_iso[:10]}).")],
        structured_content={"ok": True, "mode": "dashboard", "activeTab": "overview", "snapshot": snap, "exports": paths},
    )


@mcp.tool(
    name="export_doctor_sheet",
    title="Refresh Printable Doctor Sheet",
    description="Regenerate the offline HealthVault HTML Dashboard and 1-Page Printable Doctor Visit Summary.",
    meta=INLINE_META,
)
def export_doctor_sheet() -> ToolResult:
    v = _vault()
    conn = v.connect_db(read_only=False)
    v.init_db(conn)
    paths = v.render_exports(conn)
    snap = v.build_vault_snapshot(conn)
    conn.close()
    return ToolResult(
        content=[mt.TextContent(type="text", text=f"Refreshed `{paths['doctor_sheet']}`")],
        structured_content={"ok": True, "mode": "dashboard", "activeTab": "doctor_sheet", "snapshot": snap, "exports": paths},
    )


if __name__ == "__main__":
    mcp.run(show_banner=False)
