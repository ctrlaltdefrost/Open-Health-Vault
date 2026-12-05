#!/usr/bin/env python3
"""Open HealthVault — Zero-Dependency Local Medical Record, CGM & Goal Engine.

100% local SQLite database (`$HEALTH_VAULT_HOME/health_vault.db`, default `~/.health-vault`)
using only the Python 3 standard library. Normalizes 75+ lab biomarkers across Quest, LabCorp,
hospital ERs, HL7 C-CDA XML, FHIR R4 JSON, and Abbott Lingo / Dexcom / Libre CGM CSVs,
computes two-stage clinical targets, stores plain-English action plans, and renders an
interactive shadcn/ui + Recharts Dashboard + 1-Page Printable Doctor Visit Sheet.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sqlite3
import statistics
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_HOME = Path.home() / ".health-vault"
VAULT_DIR = Path(os.environ.get("HEALTH_VAULT_HOME", str(DEFAULT_HOME))).expanduser().resolve()
DB_PATH = VAULT_DIR / "health_vault.db"
EXPORTS_DIR = VAULT_DIR / "exports"
IMPORTS_DIR = VAULT_DIR / "imports"
RECORDS_DIR = VAULT_DIR / "records"


def _safe_chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Canonical Biomarker Dictionary (75+ Biomarkers + Clinical Reference Targets)
# ---------------------------------------------------------------------------

CANONICAL_BIOMARKERS: dict[str, dict[str, Any]] = {
    # Glycemic / Metabolic
    "hba1c": {"label": "Hemoglobin A1c", "category": "Glycemic", "unit": "%", "loinc": "4548-4", "dir": "lower_is_better", "p1": 6.0, "opt": 5.6},
    "eag": {"label": "Estimated Avg Glucose (eAG)", "category": "Glycemic", "unit": "mg/dL", "loinc": "27353-2", "dir": "lower_is_better", "p1": 126.0, "opt": 114.0},
    "glucose": {"label": "Glucose (Fasting / Serum)", "category": "Glycemic", "unit": "mg/dL", "loinc": "2345-7", "dir": "lower_is_better", "p1": 115.0, "opt": 99.0},
    "glucose_poc": {"label": "Glucose (Point-of-Care)", "category": "Glycemic", "unit": "mg/dL", "loinc": "2339-0"},
    "insulin_fasting": {"label": "Fasting Insulin", "category": "Glycemic", "unit": "uIU/mL", "loinc": "20448-7", "dir": "lower_is_better", "p1": 12.0, "opt": 8.0},
    "homa_ir": {"label": "HOMA-IR", "category": "Glycemic", "unit": "index", "loinc": "", "dir": "lower_is_better", "p1": 2.5, "opt": 1.5},
    "c_peptide": {"label": "C-Peptide", "category": "Glycemic", "unit": "ng/mL", "loinc": "1986-9"},
    # Lipids & Cardiovascular
    "chol_total": {"label": "Total Cholesterol", "category": "Lipids", "unit": "mg/dL", "loinc": "2093-3", "dir": "lower_is_better", "p1": 195.0, "opt": 180.0},
    "ldl_c": {"label": "LDL Cholesterol", "category": "Lipids", "unit": "mg/dL", "loinc": "13457-7", "dir": "lower_is_better", "p1": 115.0, "opt": 100.0},
    "hdl_c": {"label": "HDL Cholesterol", "category": "Lipids", "unit": "mg/dL", "loinc": "2085-9", "dir": "higher_is_better", "p1": 40.0, "opt": 50.0},
    "triglycerides": {"label": "Triglycerides", "category": "Lipids", "unit": "mg/dL", "loinc": "2571-8", "dir": "lower_is_better", "p1": 150.0, "opt": 100.0},
    "non_hdl_c": {"label": "Non-HDL Cholesterol", "category": "Lipids", "unit": "mg/dL", "loinc": "43396-1", "dir": "lower_is_better", "p1": 140.0, "opt": 130.0},
    "vldl_c": {"label": "VLDL Cholesterol", "category": "Lipids", "unit": "mg/dL", "loinc": "13458-5"},
    "chol_hdl_ratio": {"label": "Chol / HDL Ratio", "category": "Lipids", "unit": "ratio", "loinc": "9830-1"},
    "tg_hdl_ratio": {"label": "TG / HDL Ratio", "category": "Lipids", "unit": "ratio", "loinc": "", "dir": "lower_is_better", "p1": 3.0, "opt": 2.0},
    "apob": {"label": "Apolipoprotein B (ApoB)", "category": "Lipids", "unit": "mg/dL", "loinc": "1884-6", "dir": "lower_is_better", "p1": 90.0, "opt": 80.0},
    "lpa": {"label": "Lipoprotein(a) [Lp(a)]", "category": "Lipids", "unit": "nmol/L", "loinc": "43583-4"},
    # Cardiac & Inflammation
    "hs_crp": {"label": "hs-CRP (Inflammation)", "category": "Cardiac & Inflammation", "unit": "mg/L", "loinc": "30522-7", "dir": "lower_is_better", "p1": 2.0, "opt": 1.0},
    "homocysteine": {"label": "Homocysteine", "category": "Cardiac & Inflammation", "unit": "umol/L", "loinc": "13965-9", "dir": "lower_is_better", "p1": 11.0, "opt": 9.0},
    "uric_acid": {"label": "Uric Acid", "category": "Cardiac & Inflammation", "unit": "mg/dL", "loinc": "3084-1", "dir": "lower_is_better", "p1": 6.8, "opt": 6.0},
    "troponin": {"label": "Troponin", "category": "Cardiac & Inflammation", "unit": "ng/mL", "loinc": "6598-7"},
    "ck_total": {"label": "Creatine Kinase (Total CK)", "category": "Cardiac & Inflammation", "unit": "U/L", "loinc": "2157-6"},
    # Kidney & Electrolytes
    "bun": {"label": "BUN (Urea Nitrogen)", "category": "Kidney & Electrolytes", "unit": "mg/dL", "loinc": "3094-0"},
    "creatinine": {"label": "Creatinine", "category": "Kidney & Electrolytes", "unit": "mg/dL", "loinc": "2160-0"},
    "egfr": {"label": "eGFR", "category": "Kidney & Electrolytes", "unit": "mL/min/1.73m2", "loinc": "98979-8"},
    "cystatin_c": {"label": "Cystatin C", "category": "Kidney & Electrolytes", "unit": "mg/L", "loinc": "33863-2"},
    "bun_creat_ratio": {"label": "BUN / Creatinine Ratio", "category": "Kidney & Electrolytes", "unit": "ratio", "loinc": "3097-3"},
    "uacr": {"label": "Urine Albumin/Creatinine Ratio (uACR)", "category": "Kidney & Electrolytes", "unit": "mg/g", "loinc": "9318-7", "dir": "lower_is_better", "p1": 30.0, "opt": 15.0},
    "sodium": {"label": "Sodium", "category": "Kidney & Electrolytes", "unit": "mmol/L", "loinc": "2951-2"},
    "potassium": {"label": "Potassium", "category": "Kidney & Electrolytes", "unit": "mmol/L", "loinc": "2823-3"},
    "chloride": {"label": "Chloride", "category": "Kidney & Electrolytes", "unit": "mmol/L", "loinc": "2075-0"},
    "co2": {"label": "Carbon Dioxide (Bicarbonate)", "category": "Kidney & Electrolytes", "unit": "mmol/L", "loinc": "2028-9"},
    "anion_gap": {"label": "Anion Gap", "category": "Kidney & Electrolytes", "unit": "mmol/L", "loinc": "33037-3"},
    "calcium": {"label": "Calcium", "category": "Kidney & Electrolytes", "unit": "mg/dL", "loinc": "17861-6"},
    "magnesium": {"label": "Magnesium", "category": "Kidney & Electrolytes", "unit": "mg/dL", "loinc": "19123-9"},
    # Liver & Proteins
    "ast": {"label": "AST (SGOT)", "category": "Liver & Proteins", "unit": "U/L", "loinc": "1920-8"},
    "alt": {"label": "ALT (SGPT)", "category": "Liver & Proteins", "unit": "U/L", "loinc": "1742-6", "dir": "lower_is_better", "p1": 35.0, "opt": 25.0},
    "alk_phos": {"label": "Alkaline Phosphatase", "category": "Liver & Proteins", "unit": "U/L", "loinc": "6768-6"},
    "ggt": {"label": "GGT", "category": "Liver & Proteins", "unit": "U/L", "loinc": "2324-2"},
    "bilirubin_total": {"label": "Total Bilirubin", "category": "Liver & Proteins", "unit": "mg/dL", "loinc": "1975-2"},
    "protein_total": {"label": "Total Protein", "category": "Liver & Proteins", "unit": "g/dL", "loinc": "2885-2"},
    "albumin": {"label": "Albumin", "category": "Liver & Proteins", "unit": "g/dL", "loinc": "1751-7"},
    "globulin": {"label": "Globulin", "category": "Liver & Proteins", "unit": "g/dL", "loinc": "10834-0"},
    "ag_ratio": {"label": "Albumin / Globulin Ratio", "category": "Liver & Proteins", "unit": "ratio", "loinc": "1759-0"},
    # Thyroid
    "tsh": {"label": "TSH", "category": "Thyroid", "unit": "mIU/L", "loinc": "3016-3"},
    "free_t4": {"label": "Free T4", "category": "Thyroid", "unit": "ng/dL", "loinc": "3024-7"},
    "free_t3": {"label": "Free T3", "category": "Thyroid", "unit": "pg/mL", "loinc": "3051-0"},
    # Hormones, Prostate & Vitamins
    "psa": {"label": "PSA (Prostate-Specific Antigen)", "category": "Hormones & Vitamins", "unit": "ng/mL", "loinc": "2857-1", "dir": "lower_is_better", "p1": 4.0, "opt": 2.5},
    "testosterone_total": {"label": "Total Testosterone", "category": "Hormones & Vitamins", "unit": "ng/dL", "loinc": "2986-8"},
    "testosterone_free": {"label": "Free Testosterone", "category": "Hormones & Vitamins", "unit": "pg/mL", "loinc": "2991-8"},
    "shbg": {"label": "SHBG", "category": "Hormones & Vitamins", "unit": "nmol/L", "loinc": "13967-5"},
    "vitamin_d": {"label": "Vitamin D, 25-OH", "category": "Hormones & Vitamins", "unit": "ng/mL", "loinc": "1989-3", "dir": "higher_is_better", "p1": 30.0, "opt": 45.0},
    "vitamin_b12": {"label": "Vitamin B12", "category": "Hormones & Vitamins", "unit": "pg/mL", "loinc": "2132-9", "dir": "higher_is_better", "p1": 400.0, "opt": 550.0},
    "folate": {"label": "Folate", "category": "Hormones & Vitamins", "unit": "ng/mL", "loinc": "2284-8"},
    "ferritin": {"label": "Ferritin", "category": "Hormones & Vitamins", "unit": "ng/mL", "loinc": "2276-4"},
    "iron_total": {"label": "Iron, Total", "category": "Hormones & Vitamins", "unit": "ug/dL", "loinc": "2498-4"},
    "tibc": {"label": "TIBC", "category": "Hormones & Vitamins", "unit": "ug/dL", "loinc": "2500-7"},
    "iron_sat": {"label": "Iron % Saturation", "category": "Hormones & Vitamins", "unit": "%", "loinc": "2502-3"},
    # Hematology / CBC
    "wbc": {"label": "WBC (White Blood Cells)", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "6690-2"},
    "rbc": {"label": "RBC (Red Blood Cells)", "category": "Hematology (CBC)", "unit": "x10^6/uL", "loinc": "789-8"},
    "hemoglobin": {"label": "Hemoglobin", "category": "Hematology (CBC)", "unit": "g/dL", "loinc": "718-7"},
    "hematocrit": {"label": "Hematocrit", "category": "Hematology (CBC)", "unit": "%", "loinc": "4544-3"},
    "mcv": {"label": "MCV", "category": "Hematology (CBC)", "unit": "fL", "loinc": "787-2"},
    "mch": {"label": "MCH", "category": "Hematology (CBC)", "unit": "pg", "loinc": "785-6"},
    "mchc": {"label": "MCHC", "category": "Hematology (CBC)", "unit": "g/dL", "loinc": "786-4"},
    "rdw": {"label": "RDW", "category": "Hematology (CBC)", "unit": "%", "loinc": "788-0"},
    "rdw_sd": {"label": "RDW-SD", "category": "Hematology (CBC)", "unit": "fL", "loinc": "21000-5"},
    "platelets": {"label": "Platelets", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "777-3"},
    "mpv": {"label": "MPV", "category": "Hematology (CBC)", "unit": "fL", "loinc": "32623-1"},
    "neutrophils_pct": {"label": "Neutrophils %", "category": "Hematology (CBC)", "unit": "%", "loinc": "770-8"},
    "lymphocytes_pct": {"label": "Lymphocytes %", "category": "Hematology (CBC)", "unit": "%", "loinc": "736-9"},
    "monocytes_pct": {"label": "Monocytes %", "category": "Hematology (CBC)", "unit": "%", "loinc": "5905-5"},
    "eosinophils_pct": {"label": "Eosinophils %", "category": "Hematology (CBC)", "unit": "%", "loinc": "713-8"},
    "basophils_pct": {"label": "Basophils %", "category": "Hematology (CBC)", "unit": "%", "loinc": "706-2"},
    "neutrophils_abs": {"label": "Absolute Neutrophils", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "751-8"},
    "lymphocytes_abs": {"label": "Absolute Lymphocytes", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "731-0"},
    "monocytes_abs": {"label": "Absolute Monocytes", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "742-7"},
    "eosinophils_abs": {"label": "Absolute Eosinophils", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "711-2"},
    "basophils_abs": {"label": "Absolute Basophils", "category": "Hematology (CBC)", "unit": "x10^3/uL", "loinc": "704-7"},
    # Coagulation
    "pt": {"label": "Prothrombin Time (PT)", "category": "Coagulation", "unit": "seconds", "loinc": "5902-2"},
    "inr": {"label": "INR", "category": "Coagulation", "unit": "ratio", "loinc": "6301-6"},
}

NAME_ALIAS_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"hemoglobin\s*a1c|hba1c|\ba1c\b", re.I), "hba1c"),
    (re.compile(r"estimated\s*avg\s*glucose|\beag\b", re.I), "eag"),
    (re.compile(r"glucose.*poc|poc.*glucose", re.I), "glucose_poc"),
    (re.compile(r"^glucose(\s+lvl|\s*,\s*serum|\s+fasting)?$", re.I), "glucose"),
    (re.compile(r"insulin", re.I), "insulin_fasting"),
    (re.compile(r"homa[\s-]*ir", re.I), "homa_ir"),
    (re.compile(r"c[\s-]*peptide", re.I), "c_peptide"),
    (re.compile(r"cholesterol,\s*total|total\s+cholesterol", re.I), "chol_total"),
    (re.compile(r"non[\s-]*hdl", re.I), "non_hdl_c"),
    (re.compile(r"^vldl", re.I), "vldl_c"),
    (re.compile(r"^ldl|ldl[\s-]*chol", re.I), "ldl_c"),
    (re.compile(r"^hdl|hdl[\s-]*chol", re.I), "hdl_c"),
    (re.compile(r"triglyceride", re.I), "triglycerides"),
    (re.compile(r"chol\s*/\s*hdl", re.I), "chol_hdl_ratio"),
    (re.compile(r"tg\s*/\s*hdl|trig.*hdl\s+ratio", re.I), "tg_hdl_ratio"),
    (re.compile(r"apolipoprotein\s*b|\bapob\b", re.I), "apob"),
    (re.compile(r"lipoprotein\s*\(\s*a\s*\)|\blp\s*\(\s*a\s*\)", re.I), "lpa"),
    (re.compile(r"hs[\s-]*crp|c[\s-]*reactive\s+protein", re.I), "hs_crp"),
    (re.compile(r"homocysteine", re.I), "homocysteine"),
    (re.compile(r"uric\s+acid", re.I), "uric_acid"),
    (re.compile(r"troponin", re.I), "troponin"),
    (re.compile(r"total\s*ck|creatine\s*kinase", re.I), "ck_total"),
    (re.compile(r"bun\s*/\s*creat", re.I), "bun_creat_ratio"),
    (re.compile(r"^bun$|urea\s+nitrogen", re.I), "bun"),
    (re.compile(r"albumin.*urine|uacr|microalbumin", re.I), "uacr"),
    (re.compile(r"cystatin", re.I), "cystatin_c"),
    (re.compile(r"^creatinine(\s+lvl|\s*,\s*serum)?$", re.I), "creatinine"),
    (re.compile(r"^egfr", re.I), "egfr"),
    (re.compile(r"^sodium", re.I), "sodium"),
    (re.compile(r"^potassium", re.I), "potassium"),
    (re.compile(r"^chloride", re.I), "chloride"),
    (re.compile(r"^co2$|carbon\s+dioxide|bicarbonate", re.I), "co2"),
    (re.compile(r"^agap$|anion\s+gap", re.I), "anion_gap"),
    (re.compile(r"^calcium", re.I), "calcium"),
    (re.compile(r"^magnesium", re.I), "magnesium"),
    (re.compile(r"^ast$|aspartate\s+aminotransferase|sgot", re.I), "ast"),
    (re.compile(r"^alt$|alanine\s+aminotransferase|sgpt", re.I), "alt"),
    (re.compile(r"alkaline\s+phosphatase|alk\s*phos", re.I), "alk_phos"),
    (re.compile(r"\bggt\b|gamma[\s-]*glutamyl", re.I), "ggt"),
    (re.compile(r"bilirubin", re.I), "bilirubin_total"),
    (re.compile(r"protein,\s*total|total\s+protein", re.I), "protein_total"),
    (re.compile(r"albumin\s*/\s*globulin|a/g\s+ratio", re.I), "ag_ratio"),
    (re.compile(r"^albumin$", re.I), "albumin"),
    (re.compile(r"^globulin$", re.I), "globulin"),
    (re.compile(r"^tsh$|thyroid\s+stimulating", re.I), "tsh"),
    (re.compile(r"free\s*t4|thyroxine,\s*free", re.I), "free_t4"),
    (re.compile(r"free\s*t3|triiodothyronine,\s*free", re.I), "free_t3"),
    (re.compile(r"\bpsa\b|prostate[\s-]*specific", re.I), "psa"),
    (re.compile(r"testosterone,\s*free|free\s+testosterone", re.I), "testosterone_free"),
    (re.compile(r"testosterone", re.I), "testosterone_total"),
    (re.compile(r"\bshbg\b|sex\s+hormone\s+binding", re.I), "shbg"),
    (re.compile(r"vitamin\s*d|25[\s-]*hydroxy", re.I), "vitamin_d"),
    (re.compile(r"vitamin\s*b[\s-]*12|cobalamin", re.I), "vitamin_b12"),
    (re.compile(r"folate|folic\s+acid", re.I), "folate"),
    (re.compile(r"ferritin", re.I), "ferritin"),
    (re.compile(r"iron.*sat|%\s*saturation", re.I), "iron_sat"),
    (re.compile(r"\btibc\b|iron\s+binding", re.I), "tibc"),
    (re.compile(r"^iron(,\s*total)?$", re.I), "iron_total"),
    (re.compile(r"^wbc$|white\s+blood\s+cell", re.I), "wbc"),
    (re.compile(r"^rbc$|red\s+blood\s+cell", re.I), "rbc"),
    (re.compile(r"^hgb$|^hemoglobin$", re.I), "hemoglobin"),
    (re.compile(r"^hct$|^hematocrit$", re.I), "hematocrit"),
    (re.compile(r"^mcv$", re.I), "mcv"),
    (re.compile(r"^mch$", re.I), "mch"),
    (re.compile(r"^mchc$", re.I), "mchc"),
    (re.compile(r"^rdw-sd$", re.I), "rdw_sd"),
    (re.compile(r"^rdw$", re.I), "rdw"),
    (re.compile(r"^platelet", re.I), "platelets"),
    (re.compile(r"^mpv$", re.I), "mpv"),
    (re.compile(r"neutro.*abs|absolute\s+neutrophil", re.I), "neutrophils_abs"),
    (re.compile(r"lymph.*abs|absolute\s+lymphocyte", re.I), "lymphocytes_abs"),
    (re.compile(r"mono.*abs|absolute\s+monocyte", re.I), "monocytes_abs"),
    (re.compile(r"eos.*abs|absolute\s+eosinophil", re.I), "eosinophils_abs"),
    (re.compile(r"baso.*abs|absolute\s+basophil", re.I), "basophils_abs"),
    (re.compile(r"^neutro(\s+auto)?$|^neutrophils$", re.I), "neutrophils_pct"),
    (re.compile(r"^lymph(\s+auto)?$|^lymphocytes$", re.I), "lymphocytes_pct"),
    (re.compile(r"^mono(\s+auto)?$|^monocytes$", re.I), "monocytes_pct"),
    (re.compile(r"^eos(\s+auto)?$|^eosinophils$", re.I), "eosinophils_pct"),
    (re.compile(r"^basophil(\s+auto)?$|^basophils$", re.I), "basophils_pct"),
    (re.compile(r"^pt$|prothrombin\s+time", re.I), "pt"),
    (re.compile(r"^inr$", re.I), "inr"),
]


def resolve_canonical_code(raw_name: str) -> str:
    cleaned = raw_name.strip()
    for pat, code in NAME_ALIAS_MAP:
        if pat.search(cleaned):
            return code
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_")
    return slug or "other"


LOINC_TO_CANONICAL: dict[str, str] = {
    str(meta["loinc"]): code
    for code, meta in CANONICAL_BIOMARKERS.items()
    if meta.get("loinc")
}
LOINC_TO_CANONICAL.update({
    # Multi-LOINC synonyms across Epic MyChart, Cerner/Oracle Health, Athenahealth, Quest & LabCorp
    "17856-6": "hba1c", "4549-2": "hba1c", "59261-8": "hba1c",
    "1558-6": "glucose", "14749-6": "glucose", "2339-0": "glucose_poc",
    "18262-6": "ldl_c", "2089-1": "ldl_c", "11054-4": "ldl_c",
    "49130-8": "hdl_c", "12951-0": "triglycerides", "2091-7": "vldl_c",
    "10835-7": "lpa", "1988-5": "hs_crp",
    "48642-3": "egfr", "48643-1": "egfr", "62238-1": "egfr", "88294-4": "egfr", "69405-9": "egfr",
    "38483-4": "creatinine", "6299-2": "bun",
    "14959-1": "uacr", "13705-9": "uacr", "32294-1": "uacr",
    "11579-0": "tsh", "62292-8": "vitamin_d", "35365-6": "vitamin_d",
})


def normalize_lab_value(
    canonical_code: str, value_num: float | None, raw_unit: str
) -> tuple[float | None, str]:
    meta = CANONICAL_BIOMARKERS.get(canonical_code)
    target_unit = str(meta["unit"]) if meta else raw_unit
    if value_num is None:
        return None, target_unit
    u_low = (raw_unit or "").lower().strip()
    if target_unit == "x10^3/uL" and u_low in ("cells/ul", "cells/mcl", "/ul", "/mcl"):
        return round(value_num / 1000.0, 4), target_unit
    return value_num, target_unit


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = re.search(r"[-+]?\d+(?:\.\d+)?", str(raw).replace(",", ""))
    return float(m.group(0)) if m else None


def _format_height(inches: float | None) -> str:
    if not inches:
        return ""
    ft = int(inches // 12)
    rem = round(inches - ft * 12)
    if rem == 12:
        ft += 1
        rem = 0
    return f"{ft}'{rem}\""


# ---------------------------------------------------------------------------
# Database Connection & Schema
# ---------------------------------------------------------------------------


def ensure_dirs() -> None:
    for d in (VAULT_DIR, EXPORTS_DIR, IMPORTS_DIR, RECORDS_DIR):
        d.mkdir(parents=True, exist_ok=True)
        _safe_chmod(d, 0o700)


def connect_db(read_only: bool = False) -> sqlite3.Connection:
    ensure_dirs()
    if read_only and DB_PATH.exists():
        uri = f"file:{DB_PATH}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    else:
        conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
        if DB_PATH.exists():
            _safe_chmod(DB_PATH, 0o600)
    conn.row_factory = sqlite3.Row
    if not read_only:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS patient_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    full_name TEXT NOT NULL DEFAULT 'My HealthVault',
    dob TEXT NOT NULL DEFAULT '',
    sex TEXT NOT NULL DEFAULT '',
    height_display TEXT DEFAULT '',
    height_inches REAL,
    blood_type TEXT DEFAULT '',
    allergies TEXT DEFAULT 'None reported',
    smoking_status TEXT DEFAULT '',
    nicotine_notes TEXT DEFAULT '',
    address TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    email TEXT DEFAULT '',
    tribal_health_notes TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS encounters (
    encounter_id TEXT PRIMARY KEY,
    encounter_date TEXT NOT NULL,
    facility TEXT NOT NULL,
    provider TEXT,
    encounter_type TEXT NOT NULL,
    portal_source TEXT,
    reason_for_visit TEXT,
    diagnoses TEXT,
    summary_notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vitals (
    vital_id TEXT PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    encounter_id TEXT REFERENCES encounters(encounter_id),
    facility TEXT,
    systolic_mmhg INTEGER,
    diastolic_mmhg INTEGER,
    pulse_bpm INTEGER,
    weight_lbs REAL,
    weight_note TEXT,
    height_in REAL,
    bmi REAL,
    spo2_pct REAL,
    temp_f REAL,
    resp_rate INTEGER,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS lab_results (
    result_id TEXT PRIMARY KEY,
    collected_at TEXT NOT NULL,
    collected_date TEXT NOT NULL,
    encounter_id TEXT REFERENCES encounters(encounter_id),
    facility TEXT NOT NULL,
    panel_name TEXT NOT NULL,
    category TEXT NOT NULL,
    canonical_code TEXT NOT NULL,
    canonical_label TEXT NOT NULL,
    loinc_code TEXT,
    raw_name TEXT NOT NULL,
    value_text TEXT NOT NULL,
    value_num REAL,
    unit TEXT,
    normalized_num REAL,
    normalized_unit TEXT,
    ref_range_text TEXT,
    ref_low REAL,
    ref_high REAL,
    flag TEXT NOT NULL DEFAULT 'Normal',
    fasting_status TEXT DEFAULT 'Unknown',
    notes TEXT,
    source_system TEXT
);

CREATE INDEX IF NOT EXISTS idx_lab_results_code_date
    ON lab_results(canonical_code, collected_date DESC);
CREATE INDEX IF NOT EXISTS idx_lab_results_date
    ON lab_results(collected_date DESC);

CREATE TABLE IF NOT EXISTS medications (
    med_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    dose TEXT,
    frequency TEXT,
    timing_instructions TEXT,
    spacing_rule TEXT,
    start_date TEXT,
    end_date TEXT,
    prescriber_or_source TEXT,
    purpose TEXT,
    clinical_notes TEXT
);

CREATE TABLE IF NOT EXISTS appointments (
    appt_id TEXT PRIMARY KEY,
    scheduled_at TEXT NOT NULL,
    scheduled_date TEXT NOT NULL,
    status TEXT NOT NULL,
    facility TEXT NOT NULL,
    provider TEXT,
    address TEXT,
    phone TEXT,
    visit_type TEXT NOT NULL,
    prep_instructions TEXT,
    hcp_block_event_id TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS sync_log (
    sync_id INTEGER PRIMARY KEY AUTOINCREMENT,
    synced_at TEXT NOT NULL,
    source_portal TEXT NOT NULL,
    method TEXT NOT NULL,
    records_added INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS health_goals (
    metric_code TEXT PRIMARY KEY,
    sort_order INTEGER NOT NULL DEFAULT 10,
    category TEXT NOT NULL,
    label TEXT NOT NULL,
    direction TEXT NOT NULL,
    unit TEXT NOT NULL,
    baseline_num REAL,
    baseline_label TEXT,
    phase1_target REAL NOT NULL,
    phase1_label TEXT,
    optimal_target REAL NOT NULL,
    optimal_label TEXT,
    target_date TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS cgm_readings (
    reading_ts TEXT PRIMARY KEY,
    reading_date TEXT NOT NULL,
    hour_local INTEGER NOT NULL,
    glucose_mgdl REAL NOT NULL,
    status_flag TEXT NOT NULL DEFAULT 'in_window',
    raw_value TEXT NOT NULL,
    source_file TEXT
);

CREATE INDEX IF NOT EXISTS idx_cgm_date ON cgm_readings(reading_date DESC);

CREATE TABLE IF NOT EXISTS clinical_insights (
    insight_id TEXT PRIMARY KEY,
    sort_order INTEGER NOT NULL DEFAULT 10,
    category TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'watch',
    title TEXT NOT NULL,
    what_is_happening TEXT NOT NULL,
    action_steps TEXT NOT NULL,
    doctor_questions TEXT,
    updated_at TEXT NOT NULL
);

DROP VIEW IF EXISTS v_cgm_daily;
CREATE VIEW v_cgm_daily AS
SELECT
    reading_date,
    COUNT(*) AS readings_count,
    ROUND(AVG(glucose_mgdl), 1) AS mean_mgdl,
    ROUND(3.31 + 0.02392 * AVG(glucose_mgdl), 2) AS gmi_pct,
    ROUND(MIN(glucose_mgdl), 0) AS min_mgdl,
    ROUND(MAX(glucose_mgdl), 0) AS max_mgdl,
    ROUND(100.0 * SUM(CASE WHEN status_flag = 'in_window' AND glucose_mgdl BETWEEN 70 AND 180 THEN 1 ELSE 0 END) / COUNT(*), 1) AS tir_70_180_pct,
    ROUND(100.0 * SUM(CASE WHEN status_flag = 'in_window' AND glucose_mgdl BETWEEN 70 AND 140 THEN 1 ELSE 0 END) / COUNT(*), 1) AS tir_70_140_pct,
    SUM(CASE WHEN status_flag = 'oor_high' THEN 1 ELSE 0 END) AS oor_high_count
FROM cgm_readings
GROUP BY reading_date
ORDER BY reading_date DESC;

DROP VIEW IF EXISTS v_lab_trends;
CREATE VIEW v_lab_trends AS
SELECT
    collected_date,
    collected_at,
    category,
    panel_name,
    canonical_code,
    canonical_label,
    value_text,
    normalized_num AS value_num,
    normalized_unit AS unit,
    ref_range_text,
    ref_low,
    ref_high,
    flag,
    fasting_status,
    facility,
    notes
FROM lab_results
ORDER BY collected_date DESC, category, canonical_label;

DROP VIEW IF EXISTS v_latest_labs;
CREATE VIEW v_latest_labs AS
WITH ranked AS (
    SELECT
        l.*,
        ROW_NUMBER() OVER (
            PARTITION BY l.canonical_code
            ORDER BY l.collected_at DESC, l.collected_date DESC
        ) AS rn,
        LAG(l.normalized_num) OVER (
            PARTITION BY l.canonical_code
            ORDER BY l.collected_at ASC, l.collected_date ASC
        ) AS prev_num,
        LAG(l.collected_date) OVER (
            PARTITION BY l.canonical_code
            ORDER BY l.collected_at ASC, l.collected_date ASC
        ) AS prev_date
    FROM lab_results l
)
SELECT
    category,
    canonical_code,
    canonical_label,
    collected_date AS latest_date,
    value_text AS latest_value_text,
    normalized_num AS latest_num,
    normalized_unit AS unit,
    ref_range_text,
    flag,
    prev_date,
    prev_num,
    CASE
        WHEN normalized_num IS NOT NULL AND prev_num IS NOT NULL
        THEN ROUND(normalized_num - prev_num, 3)
        ELSE NULL
    END AS delta_num,
    facility,
    notes
FROM ranked
WHERE rn = 1
ORDER BY
    CASE category
        WHEN 'Glycemic' THEN 1
        WHEN 'Lipids' THEN 2
        WHEN 'Cardiac & Inflammation' THEN 3
        WHEN 'Kidney & Electrolytes' THEN 4
        WHEN 'Liver & Proteins' THEN 5
        WHEN 'Thyroid' THEN 6
        WHEN 'Hormones & Vitamins' THEN 7
        WHEN 'Hematology (CBC)' THEN 8
        ELSE 9
    END,
    canonical_label;

DROP VIEW IF EXISTS v_vitals_history;
CREATE VIEW v_vitals_history AS
SELECT
    recorded_at,
    facility,
    systolic_mmhg,
    diastolic_mmhg,
    CASE
        WHEN systolic_mmhg IS NOT NULL AND diastolic_mmhg IS NOT NULL
        THEN systolic_mmhg || '/' || diastolic_mmhg || ' mmHg'
        ELSE NULL
    END AS bp_display,
    pulse_bpm,
    weight_lbs,
    weight_note,
    bmi,
    spo2_pct,
    temp_f,
    notes
FROM vitals
ORDER BY recorded_at DESC;

DROP VIEW IF EXISTS v_active_regimen;
CREATE VIEW v_active_regimen AS
SELECT
    med_id,
    kind,
    status,
    name,
    dose,
    frequency,
    timing_instructions,
    spacing_rule,
    start_date,
    prescriber_or_source,
    purpose,
    clinical_notes
FROM medications
ORDER BY
    CASE status WHEN 'active' THEN 1 WHEN 'declined_or_held' THEN 2 ELSE 3 END,
    CASE kind WHEN 'prescription' THEN 1 WHEN 'supplement' THEN 2 ELSE 3 END,
    name;

DROP VIEW IF EXISTS v_upcoming_appointments;
CREATE VIEW v_upcoming_appointments AS
SELECT
    appt_id,
    scheduled_date,
    scheduled_at,
    status,
    facility,
    provider,
    visit_type,
    address,
    phone,
    prep_instructions,
    hcp_block_event_id,
    notes
FROM appointments
WHERE status IN ('upcoming', 'staged_order', 'backup_hold')
ORDER BY scheduled_at ASC;

DROP VIEW IF EXISTS v_encounter_timeline;
CREATE VIEW v_encounter_timeline AS
SELECT
    encounter_date,
    facility,
    provider,
    encounter_type,
    portal_source,
    reason_for_visit,
    diagnoses,
    summary_notes
FROM encounters
ORDER BY encounter_date DESC;

DROP VIEW IF EXISTS v_goal_progress;
CREATE VIEW v_goal_progress AS
WITH latest_v AS (
    SELECT * FROM vitals WHERE weight_lbs IS NOT NULL OR systolic_mmhg IS NOT NULL ORDER BY recorded_at DESC LIMIT 1
),
latest_w AS (
    SELECT weight_lbs, SUBSTR(recorded_at, 1, 10) AS w_date FROM vitals WHERE weight_lbs IS NOT NULL ORDER BY recorded_at DESC LIMIT 1
),
latest_bp AS (
    SELECT systolic_mmhg, diastolic_mmhg, SUBSTR(recorded_at, 1, 10) AS bp_date FROM vitals WHERE systolic_mmhg IS NOT NULL ORDER BY recorded_at DESC LIMIT 1
)
SELECT
    g.metric_code,
    g.sort_order,
    g.category,
    g.label,
    g.direction,
    g.unit,
    g.baseline_num,
    g.baseline_label,
    CASE
        WHEN g.metric_code = 'weight_lbs' THEN (SELECT weight_lbs FROM latest_w)
        WHEN g.metric_code = 'bp_systolic' THEN (SELECT CAST(systolic_mmhg AS REAL) FROM latest_bp)
        WHEN g.metric_code = 'bp_diastolic' THEN (SELECT CAST(diastolic_mmhg AS REAL) FROM latest_bp)
        ELSE l.latest_num
    END AS current_num,
    CASE
        WHEN g.metric_code = 'weight_lbs' THEN (SELECT w_date FROM latest_w)
        WHEN g.metric_code IN ('bp_systolic', 'bp_diastolic') THEN (SELECT bp_date FROM latest_bp)
        ELSE l.latest_date
    END AS current_date,
    g.phase1_target,
    g.phase1_label,
    g.optimal_target,
    g.optimal_label,
    g.target_date,
    g.notes
FROM health_goals g
LEFT JOIN v_latest_labs l ON l.canonical_code = g.metric_code
ORDER BY g.sort_order ASC;
"""


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    _safe_chmod(DB_PATH, 0o600)


# ---------------------------------------------------------------------------
# Upsert Helpers & Automatic Derived Indices / Goals / Baseline Insights
# ---------------------------------------------------------------------------


def make_result_id(collected_at: str, facility: str, canonical_code: str, raw_name: str) -> str:
    digest = hashlib.sha256(
        f"{collected_at}|{facility}|{canonical_code}|{raw_name}".encode("utf-8")
    ).hexdigest()[:16]
    return f"lab_{canonical_code}_{digest}"


def upsert_lab(
    conn: sqlite3.Connection,
    *,
    collected_at: str,
    collected_date: str,
    encounter_id: str | None,
    facility: str,
    panel_name: str,
    raw_name: str,
    value_text: str,
    value_num: float | None,
    unit: str,
    ref_range_text: str,
    ref_low: float | None = None,
    ref_high: float | None = None,
    flag: str = "Normal",
    fasting_status: str = "Unknown",
    notes: str = "",
    source_system: str = "imported",
    explicit_code: str | None = None,
) -> str:
    code = explicit_code or resolve_canonical_code(raw_name)
    meta = CANONICAL_BIOMARKERS.get(code, {})
    label = str(meta.get("label", raw_name))
    category = str(meta.get("category", panel_name or "General"))
    loinc = str(meta.get("loinc", ""))
    norm_num, norm_unit = normalize_lab_value(code, value_num, unit)

    # Auto-detect High/Low flag when numeric ref bounds are supplied
    if flag == "Normal" and norm_num is not None:
        if ref_high is not None and norm_num > ref_high:
            flag = "High"
        elif ref_low is not None and norm_num < ref_low:
            flag = "Low"

    rid = make_result_id(collected_at, facility, code, raw_name)
    conn.execute(
        """
        INSERT INTO lab_results (
            result_id, collected_at, collected_date, encounter_id, facility,
            panel_name, category, canonical_code, canonical_label, loinc_code,
            raw_name, value_text, value_num, unit, normalized_num, normalized_unit,
            ref_range_text, ref_low, ref_high, flag, fasting_status, notes, source_system
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(result_id) DO UPDATE SET
            value_text = excluded.value_text,
            value_num = excluded.value_num,
            unit = excluded.unit,
            normalized_num = excluded.normalized_num,
            normalized_unit = excluded.normalized_unit,
            ref_range_text = excluded.ref_range_text,
            ref_low = excluded.ref_low,
            ref_high = excluded.ref_high,
            flag = excluded.flag,
            fasting_status = excluded.fasting_status,
            notes = excluded.notes,
            source_system = excluded.source_system
        """,
        (
            rid,
            collected_at,
            collected_date,
            encounter_id,
            facility,
            panel_name,
            category,
            code,
            label,
            loinc,
            raw_name,
            value_text,
            value_num,
            unit,
            norm_num,
            norm_unit,
            ref_range_text,
            ref_low,
            ref_high,
            flag,
            fasting_status,
            notes,
            source_system,
        ),
    )
    return code


def compute_derived_biomarkers(conn: sqlite3.Connection) -> None:
    """Auto-calculate eAG, Non-HDL-C, and TG/HDL ratio per collection date when missing."""
    dates = [r[0] for r in conn.execute("SELECT DISTINCT collected_date FROM lab_results").fetchall()]
    for d in dates:
        rows = {
            r["canonical_code"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM lab_results WHERE collected_date = ?", (d,)
            ).fetchall()
        }
        if "hba1c" in rows and "eag" not in rows and rows["hba1c"]["normalized_num"] is not None:
            a1c = float(rows["hba1c"]["normalized_num"])
            eag = round(28.7 * a1c - 46.7, 0)
            src = rows["hba1c"]
            upsert_lab(
                conn,
                collected_at=src["collected_at"],
                collected_date=d,
                encounter_id=src["encounter_id"],
                facility=src["facility"],
                panel_name="Glycemic Derived",
                raw_name="Estimated Avg Glucose (eAG)",
                value_text=f"{int(eag)} mg/dL (calc)",
                value_num=eag,
                unit="mg/dL",
                ref_range_text="< 117 mg/dL (ADA < 154)",
                ref_high=117.0,
                flag="High" if eag > 126 else "Normal",
                notes="Derived from HbA1c via ADAG formula (28.7 * A1c - 46.7)",
                source_system="derived",
                explicit_code="eag",
            )
        if "chol_total" in rows and "hdl_c" in rows and "non_hdl_c" not in rows:
            tc = rows["chol_total"]["normalized_num"]
            hdl = rows["hdl_c"]["normalized_num"]
            if tc is not None and hdl is not None:
                nhdl = round(float(tc) - float(hdl), 0)
                src = rows["chol_total"]
                upsert_lab(
                    conn,
                    collected_at=src["collected_at"],
                    collected_date=d,
                    encounter_id=src["encounter_id"],
                    facility=src["facility"],
                    panel_name="Lipid Panel",
                    raw_name="Non-HDL Cholesterol",
                    value_text=f"{int(nhdl)} mg/dL (calc)",
                    value_num=nhdl,
                    unit="mg/dL",
                    ref_range_text="< 130 mg/dL",
                    ref_high=130.0,
                    flag="High" if nhdl >= 130 else "Normal",
                    notes="Total Cholesterol minus HDL-C (captures all atherogenic particles)",
                    source_system="derived",
                    explicit_code="non_hdl_c",
                )
        if "triglycerides" in rows and "hdl_c" in rows and "tg_hdl_ratio" not in rows:
            tg = rows["triglycerides"]["normalized_num"]
            hdl = rows["hdl_c"]["normalized_num"]
            if tg is not None and hdl is not None and float(hdl) > 0:
                ratio = round(float(tg) / float(hdl), 2)
                src = rows["triglycerides"]
                upsert_lab(
                    conn,
                    collected_at=src["collected_at"],
                    collected_date=d,
                    encounter_id=src["encounter_id"],
                    facility=src["facility"],
                    panel_name="Lipid Panel",
                    raw_name="TG / HDL Ratio",
                    value_text=f"{ratio} ratio (calc)",
                    value_num=ratio,
                    unit="ratio",
                    ref_range_text="< 2.5 optimal",
                    ref_high=3.0,
                    flag="High" if ratio > 3.0 else "Normal",
                    notes="Insulin-resistance lipid surrogate (optimal < 2.0)",
                    source_system="derived",
                    explicit_code="tg_hdl_ratio",
                )


def auto_seed_goals(conn: sqlite3.Connection) -> None:
    """Ensure sensible two-stage Phase 1 -> Optimal goals exist for present labs & vitals."""
    prof = dict(conn.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone() or {})
    h_in = prof.get("height_inches")
    latest_labs = {r["canonical_code"]: dict(r) for r in conn.execute("SELECT * FROM v_latest_labs").fetchall()}
    first_labs: dict[str, dict[str, Any]] = {}
    for r in conn.execute("SELECT * FROM lab_results ORDER BY collected_date ASC").fetchall():
        if r["canonical_code"] not in first_labs and r["normalized_num"] is not None:
            first_labs[r["canonical_code"]] = dict(r)

    order_idx = 10
    for code in ("hba1c", "glucose", "ldl_c", "non_hdl_c", "triglycerides", "hdl_c", "apob", "hs_crp", "vitamin_d", "psa", "uacr", "alt"):
        if code not in latest_labs and code not in ("hba1c", "glucose", "ldl_c", "triglycerides", "hdl_c"):
            continue
        meta = CANONICAL_BIOMARKERS.get(code, {})
        if "p1" not in meta:
            continue
        base_r = first_labs.get(code) or latest_labs.get(code) or {}
        base_num = base_r.get("normalized_num") if "normalized_num" in base_r else base_r.get("latest_num")
        base_dt = base_r.get("collected_date") or base_r.get("latest_date") or "Baseline"
        unit = str(meta["unit"])
        p1 = float(meta["p1"])
        opt = float(meta["opt"])
        sym = ">=" if meta["dir"] == "higher_is_better" else "<"
        conn.execute(
            """
            INSERT OR IGNORE INTO health_goals (
                metric_code, sort_order, category, label, direction, unit,
                baseline_num, baseline_label, phase1_target, phase1_label,
                optimal_target, optimal_label, target_date, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                order_idx,
                meta["category"],
                meta["label"],
                meta["dir"],
                unit,
                base_num,
                f"{base_num} {unit} ({base_dt})" if base_num is not None else "Pending baseline",
                p1,
                f"{sym} {p1:g} {unit} (Phase 1)",
                opt,
                f"{sym} {opt:g} {unit} (Optimal)",
                "",
                "Two-stage clinical milestone (editable anytime in Goal Tracker).",
            ),
        )
        order_idx += 10

    # Weight goal calibrated to height if weight exists
    w_rows = conn.execute("SELECT weight_lbs, recorded_at, height_in FROM vitals WHERE weight_lbs IS NOT NULL ORDER BY recorded_at ASC").fetchall()
    if w_rows:
        first_w = float(w_rows[0]["weight_lbs"])
        curr_w = float(w_rows[-1]["weight_lbs"])
        eff_h = float(h_in or w_rows[-1]["height_in"] or 70.0)
        bmi25_w = round(25.5 * (eff_h * eff_h) / 703.0, 0)
        if curr_w > bmi25_w + 8:
            p1_w = round(max(bmi25_w, curr_w * 0.90), 0)
            opt_w = max(bmi25_w, round(curr_w * 0.82, 0))
            dir_w = "lower_is_better"
        else:
            p1_w = round(curr_w, 0)
            opt_w = round(curr_w, 0)
            dir_w = "lower_is_better"
        conn.execute(
            """
            INSERT OR IGNORE INTO health_goals (
                metric_code, sort_order, category, label, direction, unit,
                baseline_num, baseline_label, phase1_target, phase1_label,
                optimal_target, optimal_label, target_date, notes
            ) VALUES ('weight_lbs', 15, 'Body Composition', ?, ?, 'lbs', ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (
                f"Body Weight ({_format_height(eff_h) or 'Adult'} Frame)",
                dir_w,
                first_w,
                f"{first_w:g} lbs ({w_rows[0]['recorded_at'][:10]})",
                p1_w,
                f"{p1_w:g} lbs (Phase 1: -10% Metabolic)",
                opt_w,
                f"{opt_w:g} lbs (Long-Term Target)",
                "5-10% weight reduction meaningfully improves insulin sensitivity, triglycerides, and blood pressure.",
            ),
        )

    # Blood pressure goals if BP exists
    bp_rows = conn.execute("SELECT systolic_mmhg, diastolic_mmhg, recorded_at FROM vitals WHERE systolic_mmhg IS NOT NULL ORDER BY recorded_at ASC").fetchall()
    if bp_rows:
        s0, d0, dt0 = bp_rows[0]["systolic_mmhg"], bp_rows[0]["diastolic_mmhg"], bp_rows[0]["recorded_at"][:10]
        conn.execute(
            """
            INSERT OR IGNORE INTO health_goals (
                metric_code, sort_order, category, label, direction, unit,
                baseline_num, baseline_label, phase1_target, phase1_label,
                optimal_target, optimal_label, target_date, notes
            ) VALUES
            ('bp_systolic', 85, 'Cardiovascular', 'Systolic Blood Pressure', 'lower_is_better', 'mmHg', ?, ?, 125, '< 125 mmHg', 120, '< 120 mmHg (Optimal)', '', 'ACC/AHA healthy resting systolic target < 120 mmHg.'),
            ('bp_diastolic', 86, 'Cardiovascular', 'Diastolic Blood Pressure', 'lower_is_better', 'mmHg', ?, ?, 82, '< 82 mmHg', 80, '< 80 mmHg (Optimal)', '', 'ACC/AHA healthy resting diastolic target < 80 mmHg.')
            """,
            (float(s0), f"{s0} mmHg ({dt0})", float(d0), f"{d0} mmHg ({dt0})"),
        )


def auto_seed_insights(conn: sqlite3.Connection) -> None:
    """Create baseline plain-English educational cards for out-of-range markers if empty."""
    existing = conn.execute("SELECT COUNT(*) FROM clinical_insights").fetchone()[0]
    if existing > 0:
        return
    now_iso = datetime.now().isoformat(timespec="seconds")
    by_code = {r["canonical_code"]: dict(r) for r in conn.execute("SELECT * FROM v_latest_labs").fetchall()}

    cards: list[tuple[str, int, str, str, str, str, str, str]] = []
    a1c = (by_code.get("hba1c") or {}).get("latest_num")
    gluc = (by_code.get("glucose") or {}).get("latest_num")
    if (a1c is not None and a1c >= 5.7) or (gluc is not None and gluc >= 100):
        sev = "action_needed" if (a1c and a1c >= 6.5) or (gluc and gluc >= 126) else "watch"
        cards.append((
            "ins_glycemic",
            10,
            "Glycemic & Insulin Sensitivity",
            sev,
            f"Blood Sugar & A1c Overview ({by_code.get('hba1c', {}).get('latest_value_text', ' Glucose ' + str(gluc))})",
            "Hemoglobin A1c reflects your 90-day average blood sugar, while fasting glucose reflects overnight liver glucose output. Elevations signal insulin resistance—muscles and liver need extra insulin to clear carbohydrates.",
            "1) Pair carbs with 30g+ protein and soluble fiber (vegetables, legumes, psyllium) to blunt post-meal spikes.\n2) Walk 10-15 minutes after your largest meal—contracting muscles clear glucose without needing extra insulin.\n3) Prioritize consistent sleep and review any prescribed glucose-lowering therapy with your clinician.",
            "Should we recheck HbA1c and fasting insulin in 90 days, and do I need an annual urine albumin/creatinine (uACR) screen?",
        ))

    ldl = (by_code.get("ldl_c") or {}).get("latest_num")
    tg = (by_code.get("triglycerides") or {}).get("latest_num")
    hdl = (by_code.get("hdl_c") or {}).get("latest_num")
    if (ldl is not None and ldl >= 100) or (tg is not None and tg >= 150) or (hdl is not None and hdl < 40):
        cards.append((
            "ins_lipids",
            20,
            "Lipids & Cardiovascular Risk",
            "watch" if (ldl or 0) < 160 else "action_needed",
            "Cholesterol, Triglycerides & Atherogenic Particles",
            "LDL and Non-HDL cholesterol measure plaque-forming particles in circulation, while high triglycerides + low HDL commonly track alongside carbohydrate excess and insulin resistance.",
            "1) Swap saturated fats (butter, fried foods, fatty processed meats) for olive oil, avocado, nuts, and fatty fish (omega-3s).\n2) Add 10-12g/day of viscous soluble fiber (oats, beans, psyllium husk) which binds bile acids in the gut.\n3) Cut liquid sugars and refined starches—triglycerides often drop 20-35% rapidly when glycemic spikes come down.",
            "Would checking Apolipoprotein B (ApoB) and one-time genetic Lipoprotein(a) [Lp(a)] help clarify my true cardiovascular particle risk?",
        ))

    vitd = (by_code.get("vitamin_d") or {}).get("latest_num")
    if vitd is not None and vitd < 30:
        cards.append((
            "ins_vitd",
            30,
            "Hormones & Micronutrients",
            "watch",
            f"Low Vitamin D ({by_code['vitamin_d']['latest_value_text']})",
            "25-OH Vitamin D below 30 ng/mL is below optimal sufficiency for bone density, immune regulation, muscle function, and insulin sensitivity.",
            "1) Discuss a targeted Vitamin D3 (with K2) repletion dose taken with a fat-containing meal.\n2) Recheck 25-OH Vitamin D after 8-12 weeks to confirm levels reach the 40-60 ng/mL optimal window.",
            "What daily Vitamin D3 maintenance dose do you recommend for my baseline level?",
        ))

    for cid, s_ord, cat, sev, title, what, steps, q in cards:
        conn.execute(
            """
            INSERT OR IGNORE INTO clinical_insights (
                insight_id, sort_order, category, severity, title,
                what_is_happening, action_steps, doctor_questions, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, s_ord, cat, sev, title, what, steps, q, now_iso),
        )


# ---------------------------------------------------------------------------
# Universal Importers (JSON, HL7 C-CDA XML, FHIR R4, Lingo/Dexcom/Libre CGM)
# ---------------------------------------------------------------------------


def import_structured_json(conn: sqlite3.Connection, json_path: Path) -> dict[str, int]:
    """Import AI-parsed lab PDFs/screenshots, Mere Medical exports, FHIR Bundles, or vault backups."""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if is_mere_export(payload) or is_fhir_payload(payload):
        return import_mere_or_fhir(conn, json_path)
    now_iso = datetime.now().isoformat(timespec="seconds")
    counts = {"labs": 0, "vitals": 0, "medications": 0, "appointments": 0, "encounters": 0, "goals": 0, "insights": 0}

    # Support full table backup restore (e.g., patient_profile + lab_results keys)
    if "patient_profile" in payload and isinstance(payload["patient_profile"], list):
        for p in payload["patient_profile"]:
            cols = list(p.keys())
            placeholders = ",".join(["?"] * len(cols))
            conn.execute(f"INSERT OR REPLACE INTO patient_profile ({','.join(cols)}) VALUES ({placeholders})", [p[k] for k in cols])
        for table, count_key in [
            ("encounters", "encounters"),
            ("vitals", "vitals"),
            ("lab_results", "labs"),
            ("medications", "medications"),
            ("appointments", "appointments"),
            ("health_goals", "goals"),
            ("clinical_insights", "insights"),
        ]:
            for row in payload.get(table, []):
                cols = list(row.keys())
                placeholders = ",".join(["?"] * len(cols))
                conn.execute(f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({placeholders})", [row[k] for k in cols])
                counts[count_key] += 1
        conn.commit()
        return counts

    facility = payload.get("facility", "Imported Record")
    source_system = payload.get("source_system", "ai_json_import")

    # 1. Profile
    prof = payload.get("profile")
    if isinstance(prof, dict) and prof:
        h_in = _parse_float(prof.get("height_inches") or prof.get("height_in"))
        h_disp = prof.get("height_display") or _format_height(h_in)
        conn.execute(
            """
            INSERT INTO patient_profile (
                id, full_name, dob, sex, height_display, height_inches, blood_type,
                allergies, smoking_status, nicotine_notes, address, phone, email,
                tribal_health_notes, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                full_name = COALESCE(NULLIF(excluded.full_name, ''), patient_profile.full_name),
                dob = COALESCE(NULLIF(excluded.dob, ''), patient_profile.dob),
                sex = COALESCE(NULLIF(excluded.sex, ''), patient_profile.sex),
                height_display = COALESCE(NULLIF(excluded.height_display, ''), patient_profile.height_display),
                height_inches = COALESCE(excluded.height_inches, patient_profile.height_inches),
                allergies = COALESCE(NULLIF(excluded.allergies, ''), patient_profile.allergies),
                smoking_status = COALESCE(NULLIF(excluded.smoking_status, ''), patient_profile.smoking_status),
                nicotine_notes = COALESCE(NULLIF(excluded.nicotine_notes, ''), patient_profile.nicotine_notes),
                updated_at = excluded.updated_at
            """,
            (
                prof.get("full_name", "My HealthVault"),
                prof.get("dob", ""),
                prof.get("sex", ""),
                h_disp,
                h_in,
                prof.get("blood_type", ""),
                prof.get("allergies", "None reported"),
                prof.get("smoking_status", ""),
                prof.get("nicotine_notes", ""),
                prof.get("address", ""),
                prof.get("phone", ""),
                prof.get("email", ""),
                prof.get("notes", ""),
                now_iso,
            ),
        )

    # 2. Encounters
    for e in payload.get("encounters", []):
        edate = e.get("encounter_date") or now_iso[:10]
        efac = e.get("facility", facility)
        eid = e.get("encounter_id") or ("enc_" + hashlib.sha256(f"{edate}|{efac}".encode()).hexdigest()[:12])
        conn.execute(
            """
            INSERT OR REPLACE INTO encounters (
                encounter_id, encounter_date, facility, provider, encounter_type,
                portal_source, reason_for_visit, diagnoses, summary_notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                edate,
                efac,
                e.get("provider", ""),
                e.get("encounter_type", "Visit / Lab Review"),
                source_system,
                e.get("reason_for_visit", ""),
                e.get("diagnoses", ""),
                e.get("summary_notes", ""),
                now_iso,
            ),
        )
        counts["encounters"] += 1

    # 3. Vitals
    cur_prof = dict(conn.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone() or {})
    default_h = cur_prof.get("height_inches")
    for v in payload.get("vitals", []):
        rec_at = v.get("recorded_at") or v.get("date") or now_iso
        if len(rec_at) == 10:
            rec_at = f"{rec_at}T09:00:00"
        vfac = v.get("facility", facility)
        vid = v.get("vital_id") or ("vit_" + hashlib.sha256(f"{rec_at}|{vfac}".encode()).hexdigest()[:12])
        w_lbs = _parse_float(v.get("weight_lbs"))
        h_val = _parse_float(v.get("height_in")) or default_h
        bmi = _parse_float(v.get("bmi"))
        if bmi is None and w_lbs and h_val and h_val > 0:
            bmi = round((w_lbs / (h_val * h_val)) * 703.0, 1)
        conn.execute(
            """
            INSERT OR REPLACE INTO vitals (
                vital_id, recorded_at, encounter_id, facility, systolic_mmhg, diastolic_mmhg,
                pulse_bpm, weight_lbs, weight_note, height_in, bmi, spo2_pct, temp_f, resp_rate, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vid,
                rec_at,
                v.get("encounter_id"),
                vfac,
                v.get("systolic_mmhg"),
                v.get("diastolic_mmhg"),
                v.get("pulse_bpm"),
                w_lbs,
                v.get("weight_note") or (f"{w_lbs:g} lbs" if w_lbs else None),
                h_val,
                bmi,
                _parse_float(v.get("spo2_pct")),
                _parse_float(v.get("temp_f")),
                v.get("resp_rate"),
                v.get("notes", ""),
            ),
        )
        counts["vitals"] += 1

    # 4. Labs
    for item in payload.get("labs", []):
        col_at = item.get("collected_at") or item.get("collected_date") or item.get("date") or now_iso
        col_date = (item.get("collected_date") or col_at)[:10]
        if len(col_at) == 10:
            col_at = f"{col_date}T08:00:00"
        raw_name = item.get("raw_name") or item.get("name") or "Biomarker"
        unit = str(item.get("unit", ""))
        vnum = _parse_float(item.get("value_num"))
        raw_val = item.get("value_text") if "value_text" in item else item.get("value")
        vtxt = str(raw_val if raw_val is not None else "")
        if vnum is None and not vtxt.strip().startswith(("<", ">")):
            vnum = _parse_float(vtxt)
        if unit and unit.lower() not in vtxt.lower():
            vtxt = f"{vtxt} {unit}".strip()
        upsert_lab(
            conn,
            collected_at=col_at,
            collected_date=col_date,
            encounter_id=item.get("encounter_id"),
            facility=item.get("facility", facility),
            panel_name=item.get("panel_name", "Lab Panel"),
            raw_name=raw_name,
            value_text=vtxt,
            value_num=vnum,
            unit=unit,
            ref_range_text=str(item.get("ref_range_text") or item.get("ref_range") or ""),
            ref_low=_parse_float(item.get("ref_low")),
            ref_high=_parse_float(item.get("ref_high")),
            flag=item.get("flag", "Normal"),
            fasting_status=item.get("fasting_status", "Unknown"),
            notes=item.get("notes", ""),
            source_system=source_system,
            explicit_code=item.get("canonical_code"),
        )
        counts["labs"] += 1

    # 5. Medications / Supplements
    for m in payload.get("medications", []):
        mname = m["name"]
        mid = m.get("med_id") or ("med_" + re.sub(r"[^a-z0-9]+", "_", mname.lower()).strip("_")[:28])
        conn.execute(
            """
            INSERT OR REPLACE INTO medications (
                med_id, name, kind, status, dose, frequency, timing_instructions,
                spacing_rule, start_date, end_date, prescriber_or_source, purpose, clinical_notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                mname,
                m.get("kind", "prescription"),
                m.get("status", "active"),
                m.get("dose", ""),
                m.get("frequency", ""),
                m.get("timing_instructions", ""),
                m.get("spacing_rule"),
                m.get("start_date"),
                m.get("end_date"),
                m.get("prescriber_or_source", facility),
                m.get("purpose", ""),
                m.get("clinical_notes", ""),
            ),
        )
        counts["medications"] += 1

    # 6. Appointments
    for a in payload.get("appointments", []):
        s_at = a.get("scheduled_at") or a.get("scheduled_date") or now_iso[:10]
        s_date = s_at[:10]
        aid = a.get("appt_id") or ("appt_" + hashlib.sha256(f"{s_date}|{a.get('facility', '')}".encode()).hexdigest()[:10])
        conn.execute(
            """
            INSERT OR REPLACE INTO appointments (
                appt_id, scheduled_at, scheduled_date, status, facility, provider,
                address, phone, visit_type, prep_instructions, hcp_block_event_id, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                s_at,
                s_date,
                a.get("status", "upcoming"),
                a.get("facility", facility),
                a.get("provider", ""),
                a.get("address", ""),
                a.get("phone", ""),
                a.get("visit_type", "Follow-up Visit"),
                a.get("prep_instructions", ""),
                a.get("hcp_block_event_id"),
                a.get("notes", ""),
            ),
        )
        counts["appointments"] += 1

    # 7. Custom Goals
    for idx, g in enumerate(payload.get("goals", []), start=1):
        conn.execute(
            """
            INSERT OR REPLACE INTO health_goals (
                metric_code, sort_order, category, label, direction, unit,
                baseline_num, baseline_label, phase1_target, phase1_label,
                optimal_target, optimal_label, target_date, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                g["metric_code"],
                g.get("sort_order", idx * 10),
                g.get("category", "General"),
                g.get("label", g["metric_code"]),
                g.get("direction", "lower_is_better"),
                g.get("unit", ""),
                _parse_float(g.get("baseline_num")),
                g.get("baseline_label", ""),
                float(g["phase1_target"]),
                g.get("phase1_label", ""),
                float(g["optimal_target"]),
                g.get("optimal_label", ""),
                g.get("target_date", ""),
                g.get("notes", ""),
            ),
        )
        counts["goals"] += 1

    # 8. Plain-English Clinical Insights & Action Steps
    for idx, ins in enumerate(payload.get("insights", []), start=1):
        title = ins["title"]
        iid = ins.get("insight_id") or ("ins_" + re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:24])
        steps_val = ins.get("action_steps", "")
        if isinstance(steps_val, list):
            steps_val = "\n".join(f"{i+1}) {s}" for i, s in enumerate(steps_val))
        q_val = ins.get("doctor_questions", "")
        if isinstance(q_val, list):
            q_val = " • ".join(q_val)
        conn.execute(
            """
            INSERT OR REPLACE INTO clinical_insights (
                insight_id, sort_order, category, severity, title,
                what_is_happening, action_steps, doctor_questions, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                iid,
                ins.get("sort_order", idx * 10),
                ins.get("category", "Summary"),
                ins.get("severity", "watch"),
                title,
                ins.get("what_is_happening", ""),
                str(steps_val),
                str(q_val),
                now_iso,
            ),
        )
        counts["insights"] += 1

    compute_derived_biomarkers(conn)
    auto_seed_goals(conn)
    auto_seed_insights(conn)

    conn.execute(
        "INSERT INTO sync_log (synced_at, source_portal, method, records_added, notes) VALUES (?, ?, ?, ?, ?)",
        (now_iso, facility, "import_json", sum(counts.values()), str(json_path.name)),
    )
    conn.commit()
    return counts


# Backward-compatible alias for MCP server
def import_chrome_json(conn: sqlite3.Connection, json_path: Path) -> int:
    counts = import_structured_json(conn, json_path)
    return sum(counts.values())


def is_mere_export(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    cols = payload.get("collections")
    if isinstance(cols, list) and any(
        isinstance(c, dict) and c.get("name") in ("clinical_documents", "connection_documents", "user_documents")
        for c in cols
    ):
        return True
    return bool(payload.get("encrypted") and "collections" in payload)


def is_fhir_payload(payload: Any) -> bool:
    if isinstance(payload, dict):
        rt = payload.get("resourceType")
        return rt in ("Bundle", "Observation", "Patient", "MedicationRequest", "MedicationStatement", "DiagnosticReport")
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return bool(payload[0].get("resourceType") or (payload[0].get("data_record") or {}).get("raw"))
    return False


VITAL_LOINC_SET = {
    "85354-9", "55284-4",  # Blood pressure panel
    "8480-6",  # Systolic BP
    "8462-4",  # Diastolic BP
    "29463-7", "3141-9",  # Body weight
    "8302-2", "3137-7",   # Body height
    "39156-5",            # BMI
    "8867-4",             # Heart rate / pulse
    "59408-5", "2708-6",  # SpO2
    "8310-5",             # Body temperature
    "9279-1",             # Respiratory rate
}


def _extract_codings(code_obj: Any) -> tuple[str, list[str]]:
    """Return (display_name, list_of_codes) from a FHIR CodeableConcept."""
    if not isinstance(code_obj, dict):
        return ("", [])
    codings = [c for c in (code_obj.get("coding") or []) if isinstance(c, dict)]
    codes = [str(c["code"]).strip() for c in codings if c.get("code")]
    disp = (
        str(code_obj.get("text") or "").strip()
        or next((str(c.get("display")).strip() for c in codings if c.get("display")), "")
    )
    return (disp, codes)


def _extract_obs_quantity(node: dict[str, Any]) -> tuple[float | None, str, str]:
    """Return (value_num, unit, value_text) from an Observation or Observation.component."""
    vq = node.get("valueQuantity")
    if isinstance(vq, dict) and vq.get("value") is not None:
        vnum = _parse_float(vq.get("value"))
        unit = str(vq.get("unit") or vq.get("code") or "").strip()
        if unit in ("[lb_av]", "lb_av"):
            unit = "lbs"
        elif unit in ("[in_i]", "in_i"):
            unit = "in"
        elif unit == "Cel":
            unit = "C"
        vtxt = f"{vq.get('value')} {unit}".strip()
        return (vnum, unit, vtxt)
    if node.get("valueString") is not None:
        vs = str(node["valueString"]).strip()
        vnum = None if vs.startswith(("<", ">")) else _parse_float(vs)
        return (vnum, "", vs)
    if node.get("valueInteger") is not None:
        vi = float(node["valueInteger"])
        return (vi, "", str(node["valueInteger"]))
    return (None, "", "")


def import_mere_or_fhir(conn: sqlite3.Connection, json_path: Path) -> dict[str, int]:
    """Import a Mere Medical RxDB JSON backup (`app.meremedical.co` / self-hosted) or FHIR R4/DSTU2 Bundle."""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and payload.get("encrypted") is True:
        raise ValueError(
            "This Mere Medical export is password-encrypted at rest. In Mere Settings -> Privacy & Security, "
            "export an unencrypted JSON backup so HealthVault can parse the FHIR records locally."
        )

    now_iso = datetime.now().isoformat(timespec="seconds")
    counts = {"labs": 0, "vitals": 0, "medications": 0, "encounters": 0, "allergies": 0}
    source_tag = "mere_medical_fhir" if is_mere_export(payload) else "fhir_bundle"

    # Unwrap Mere Medical collections OR standard FHIR Bundle / resource list
    conn_names: dict[str, str] = {}
    mere_users: list[dict[str, Any]] = []
    wrapped_items: list[tuple[dict[str, Any], str, str, list[str]]] = []

    if is_mere_export(payload):
        for col in payload.get("collections") or []:
            if not isinstance(col, dict):
                continue
            cname = col.get("name")
            docs = [d for d in (col.get("docs") or []) if isinstance(d, dict)]
            if cname == "connection_documents":
                for d in docs:
                    cid = str(d.get("id") or "")
                    label = str(d.get("name") or d.get("source") or "Mere Medical Sync").strip()
                    if cid:
                        conn_names[cid] = label
            elif cname == "user_documents":
                mere_users.extend(docs)
            elif cname == "clinical_documents":
                for d in docs:
                    cid = str(d.get("connection_record_id") or "")
                    fac = conn_names.get(cid) or "Mere Medical Sync"
                    dr = d.get("data_record") or {}
                    raw = dr.get("raw")
                    if isinstance(raw, str):
                        try:
                            raw = json.loads(raw)
                        except Exception:
                            continue
                    res = raw.get("resource") if isinstance(raw, dict) and isinstance(raw.get("resource"), dict) else raw
                    if not isinstance(res, dict) or not res.get("resourceType"):
                        continue
                    meta = d.get("metadata") or {}
                    fb_date = str(meta.get("date") or "")
                    fb_loincs = [str(x) for x in (meta.get("loinc_coding") or []) if x]
                    wrapped_items.append((res, fac, fb_date, fb_loincs))
    elif isinstance(payload, dict) and payload.get("resourceType") == "Bundle":
        for ent in payload.get("entry") or []:
            res = ent.get("resource") if isinstance(ent, dict) else None
            if isinstance(res, dict) and res.get("resourceType"):
                wrapped_items.append((res, "FHIR Portal Sync", "", []))
    elif isinstance(payload, dict) and payload.get("resourceType"):
        wrapped_items.append((payload, "FHIR Portal Sync", "", []))
    elif isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            if item.get("resourceType"):
                wrapped_items.append((item, "FHIR Portal Sync", "", []))
            elif isinstance((item.get("data_record") or {}).get("raw"), dict):
                raw = item["data_record"]["raw"]
                res = raw.get("resource") if isinstance(raw.get("resource"), dict) else raw
                if isinstance(res, dict) and res.get("resourceType"):
                    wrapped_items.append((res, "Mere Medical Sync", "", []))

    # Pre-index Medication resources & Condition diagnoses
    med_lookup: dict[str, str] = {}
    enc_diagnoses: dict[str, list[str]] = {}
    allergy_names: list[str] = []
    discovered_patient: dict[str, str] = {}
    discovered_height_in: float | None = None

    for u in mere_users:
        fn = f"{u.get('first_name') or ''} {u.get('last_name') or ''}".strip()
        if fn:
            discovered_patient.setdefault("full_name", fn)
        if u.get("birthday"):
            discovered_patient.setdefault("dob", str(u["birthday"])[:10])
        if u.get("gender"):
            discovered_patient.setdefault("sex", str(u["gender"]).capitalize())

    for res, _fac, _fbd, _fbl in wrapped_items:
        rt = res.get("resourceType")
        if rt == "Medication" and res.get("id"):
            disp, _ = _extract_codings(res.get("code"))
            if disp:
                med_lookup[str(res["id"])] = disp
                med_lookup[f"Medication/{res['id']}"] = disp
        elif rt == "Patient":
            names = res.get("name") or []
            if isinstance(names, list) and names and isinstance(names[0], dict):
                n0 = names[0]
                full = str(n0.get("text") or "").strip()
                if not full:
                    given = " ".join(str(g) for g in (n0.get("given") or []) if g)
                    fam = str(n0.get("family") or "")
                    full = f"{given} {fam}".strip()
                if full:
                    discovered_patient["full_name"] = full
            if res.get("birthDate"):
                discovered_patient["dob"] = str(res["birthDate"])[:10]
            if res.get("gender"):
                discovered_patient["sex"] = str(res["gender"]).capitalize()
        elif rt == "AllergyIntolerance":
            vstat = json.dumps(res.get("verificationStatus") or res.get("status") or "").lower()
            if "entered-in-error" in vstat or "refuted" in vstat:
                continue
            disp, _ = _extract_codings(res.get("code") or res.get("substance"))
            if disp and disp not in allergy_names:
                allergy_names.append(disp)
                counts["allergies"] += 1
        elif rt == "Condition":
            disp, _ = _extract_codings(res.get("code"))
            enc_ref = str(((res.get("encounter") or res.get("context") or {}).get("reference")) or "")
            if disp and enc_ref:
                enc_diagnoses.setdefault(enc_ref, [])
                if disp not in enc_diagnoses[enc_ref]:
                    enc_diagnoses[enc_ref].append(disp)

    # Group clinic vitals by (facility, timestamp[:16]) so BP + Weight + Pulse merge cleanly
    vitals_buckets: dict[tuple[str, str], dict[str, Any]] = {}
    seen_meds: set[str] = set()

    def _apply_vital_code(bucket: dict[str, Any], code_str: str, raw_label: str, vnum: float | None, unit: str) -> bool:
        nonlocal discovered_height_in
        if vnum is None:
            return False
        u_low = unit.lower().strip()
        low_lbl = raw_label.lower()
        if code_str == "8480-6" or ("systolic" in low_lbl and "bp" in low_lbl or low_lbl == "systolic blood pressure"):
            bucket["systolic_mmhg"] = int(round(vnum))
            return True
        if code_str == "8462-4" or ("diastolic" in low_lbl):
            bucket["diastolic_mmhg"] = int(round(vnum))
            return True
        if code_str in ("29463-7", "3141-9") or low_lbl in ("body weight", "weight"):
            lbs = round(vnum * 2.20462, 1) if u_low in ("kg", "kilogram", "kilograms") else (
                round(vnum / 453.592, 1) if u_low in ("g", "gram", "grams") else round(vnum, 1)
            )
            bucket["weight_lbs"] = lbs
            return True
        if code_str in ("8302-2", "3137-7") or low_lbl in ("body height", "height"):
            inches = round(vnum / 2.54, 1) if u_low in ("cm", "centimeter", "centimeters") else (
                round(vnum * 39.3701, 1) if u_low in ("m", "meter", "meters") else round(vnum, 1)
            )
            if 36.0 <= inches <= 96.0:
                bucket["height_in"] = inches
                discovered_height_in = discovered_height_in or inches
                return True
        if code_str == "39156-5" or low_lbl in ("bmi", "body mass index"):
            bucket["bmi"] = round(vnum, 1)
            return True
        if code_str == "8867-4" or low_lbl in ("heart rate", "pulse", "pulse rate"):
            bucket["pulse_bpm"] = int(round(vnum))
            return True
        if code_str in ("59408-5", "2708-6") or "oxygen saturation" in low_lbl or "spo2" in low_lbl:
            bucket["spo2_pct"] = round(vnum, 1)
            return True
        if code_str == "8310-5" or "body temperature" in low_lbl or low_lbl == "temperature":
            tf = round(vnum * 9.0 / 5.0 + 32.0, 1) if (u_low in ("c", "cel", "degc") or vnum < 45.0) else round(vnum, 1)
            bucket["temp_f"] = tf
            return True
        if code_str == "9279-1" or "respiratory rate" in low_lbl:
            bucket["resp_rate"] = int(round(vnum))
            return True
        return False

    for res, default_fac, fb_date, fb_loincs in wrapped_items:
        rt = res.get("resourceType")
        if rt == "Encounter":
            eid_raw = str(res.get("id") or "")
            period = res.get("period") or {}
            edate = str(period.get("start") or fb_date or now_iso)[:10]
            efac = (
                str((res.get("serviceProvider") or {}).get("display") or "").strip()
                or next(
                    (
                        str(((loc or {}).get("location") or {}).get("display") or "").strip()
                        for loc in (res.get("location") or [])
                    ),
                    "",
                )
                or default_fac
            )
            prov = next(
                (
                    str(((p or {}).get("individual") or {}).get("display") or "").strip()
                    for p in (res.get("participant") or [])
                    if isinstance(p, dict) and ((p.get("individual") or {}).get("display"))
                ),
                "",
            )
            etype = ""
            if isinstance(res.get("type"), list) and res["type"]:
                etype, _ = _extract_codings(res["type"][0])
            if not etype and isinstance(res.get("class"), dict):
                etype = str(res["class"].get("display") or res["class"].get("code") or "")
            reason = ""
            if isinstance(res.get("reasonCode"), list) and res["reasonCode"]:
                reason, _ = _extract_codings(res["reasonCode"][0])
            diags = enc_diagnoses.get(f"Encounter/{eid_raw}") or enc_diagnoses.get(eid_raw) or []
            eid = "enc_" + hashlib.sha256(f"{edate}|{efac}|{eid_raw}".encode()).hexdigest()[:12]
            conn.execute(
                """
                INSERT OR REPLACE INTO encounters (
                    encounter_id, encounter_date, facility, provider, encounter_type,
                    portal_source, reason_for_visit, diagnoses, summary_notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid, edate, efac, prov, etype or "Clinic / Portal Visit",
                    source_tag, reason, ", ".join(diags), "", now_iso,
                ),
            )
            counts["encounters"] += 1

        elif rt in ("MedicationRequest", "MedicationStatement", "MedicationOrder", "MedicationDispense"):
            raw_status = str(res.get("status") or "active").lower().strip()
            if raw_status in ("entered-in-error", "cancelled", "draft"):
                continue
            m_disp, _ = _extract_codings(res.get("medicationCodeableConcept"))
            if not m_disp and isinstance(res.get("medicationReference"), dict):
                mref = res["medicationReference"]
                m_disp = str(mref.get("display") or med_lookup.get(str(mref.get("reference") or ""), "")).strip()
            if not m_disp:
                continue
            norm_key = re.sub(r"[^a-z0-9]+", "_", m_disp.lower()).strip("_")
            if norm_key in seen_meds and raw_status not in ("active", "intended"):
                continue
            seen_meds.add(norm_key)
            mapped_status = (
                "active" if raw_status in ("active", "intended", "unknown", "")
                else ("declined_or_held" if raw_status == "on-hold" else "discontinued")
            )
            dosage_list = res.get("dosageInstruction") or res.get("dosage") or []
            if isinstance(dosage_list, dict):
                dosage_list = [dosage_list]
            dose_txt = ""
            if isinstance(dosage_list, list) and dosage_list and isinstance(dosage_list[0], dict):
                d0 = dosage_list[0]
                dose_txt = str(d0.get("text") or d0.get("patientInstruction") or "").strip()
            start_dt = str(
                res.get("authoredOn")
                or res.get("dateWritten")
                or (res.get("effectivePeriod") or {}).get("start")
                or fb_date
                or ""
            )[:10] or None
            prescriber = str(
                ((res.get("requester") or {}).get("display"))
                or ((res.get("prescriber") or {}).get("display"))
                or default_fac
            ).strip()
            mid = "med_" + norm_key[:28]
            conn.execute(
                """
                INSERT INTO medications (
                    med_id, name, kind, status, dose, frequency, timing_instructions,
                    spacing_rule, start_date, end_date, prescriber_or_source, purpose, clinical_notes
                ) VALUES (?, ?, 'prescription', ?, ?, '', '', NULL, ?, NULL, ?, '', ?)
                ON CONFLICT(med_id) DO UPDATE SET
                    status = CASE WHEN medications.status = 'declined_or_held' THEN medications.status ELSE excluded.status END,
                    dose = COALESCE(NULLIF(excluded.dose, ''), medications.dose),
                    start_date = COALESCE(excluded.start_date, medications.start_date)
                """,
                (mid, m_disp, mapped_status, dose_txt, start_dt, prescriber, f"Imported via {source_tag}"),
            )
            counts["medications"] += 1

        elif rt == "Observation":
            obs_status = str(res.get("status") or "final").lower()
            if obs_status in ("cancelled", "entered-in-error"):
                continue
            cats_json = json.dumps(res.get("category") or []).lower()
            raw_name, codes = _extract_codings(res.get("code"))
            all_codes = list(dict.fromkeys([*codes, *fb_loincs]))
            eff = str(
                res.get("effectiveDateTime")
                or (res.get("effectivePeriod") or {}).get("start")
                or res.get("issued")
                or fb_date
                or now_iso
            )
            col_date = eff[:10]
            performers = [p for p in (res.get("performer") or []) if isinstance(p, dict)]
            facility = next((str(p.get("display")).strip() for p in performers if p.get("display")), "") or default_fac

            is_vital = ("vital-signs" in cats_json) or any(c in VITAL_LOINC_SET for c in all_codes)
            if is_vital:
                bkey = (facility, eff[:16])
                bucket = vitals_buckets.setdefault(bkey, {"recorded_at": eff, "facility": facility})
                matched_any = False
                for comp in res.get("component") or []:
                    if not isinstance(comp, dict):
                        continue
                    c_disp, c_codes = _extract_codings(comp.get("code"))
                    cvnum, cunit, _ = _extract_obs_quantity(comp)
                    for cc in (c_codes or [""]):
                        if _apply_vital_code(bucket, cc, c_disp, cvnum, cunit):
                            matched_any = True
                            break
                vnum, unit, vtxt = _extract_obs_quantity(res)
                if vnum is not None:
                    for cc in (all_codes or [""]):
                        if _apply_vital_code(bucket, cc, raw_name or "Vital", vnum, unit):
                            matched_any = True
                            break
                # Combined string BP fallback (e.g. "118/76")
                if not matched_any and "/" in vtxt:
                    m_bp = re.match(r"^\s*(\d{2,3})\s*/\s*(\d{2,3})", vtxt)
                    if m_bp:
                        bucket["systolic_mmhg"] = int(m_bp.group(1))
                        bucket["diastolic_mmhg"] = int(m_bp.group(2))
                continue

            # Laboratory Observation (or LOINC-mapped biomarker)
            explicit_code = next((LOINC_TO_CANONICAL[c] for c in all_codes if c in LOINC_TO_CANONICAL), None)
            is_lab = ("laboratory" in cats_json) or (explicit_code is not None)
            if not is_lab and "social-history" in cats_json:
                continue
            if not is_lab and not raw_name:
                continue

            obs_nodes: list[tuple[str, str | None, dict[str, Any]]] = []
            vnum, unit, vtxt = _extract_obs_quantity(res)
            if vtxt:
                obs_nodes.append((raw_name or "Lab Observation", explicit_code, res))
            elif isinstance(res.get("component"), list):
                for comp in res["component"]:
                    if not isinstance(comp, dict):
                        continue
                    c_disp, c_codes = _extract_codings(comp.get("code"))
                    c_exp = next((LOINC_TO_CANONICAL[c] for c in c_codes if c in LOINC_TO_CANONICAL), None)
                    _, _, cvtxt = _extract_obs_quantity(comp)
                    if cvtxt and (is_lab or c_exp):
                        obs_nodes.append((c_disp or raw_name or "Lab Observation", c_exp, comp))

            for node_name, node_code, node in obs_nodes:
                nvnum, nunit, nvtxt = _extract_obs_quantity(node)
                if not is_lab and node_code is None and resolve_canonical_code(node_name) not in CANONICAL_BIOMARKERS:
                    continue
                rr_list = node.get("referenceRange") or res.get("referenceRange") or []
                rr0 = rr_list[0] if rr_list and isinstance(rr_list[0], dict) else {}
                rr_txt = str(rr0.get("text") or "").strip()
                rlow = _parse_float((rr0.get("low") or {}).get("value")) if isinstance(rr0.get("low"), dict) else None
                rhigh = _parse_float((rr0.get("high") or {}).get("value")) if isinstance(rr0.get("high"), dict) else None
                if not rr_txt and (rlow is not None or rhigh is not None):
                    if rlow is not None and rhigh is not None:
                        rr_txt = f"{rlow:g} - {rhigh:g} {nunit}".strip()
                    elif rhigh is not None:
                        rr_txt = f"< {rhigh:g} {nunit}".strip()
                    elif rlow is not None:
                        rr_txt = f">= {rlow:g} {nunit}".strip()

                interp = json.dumps(node.get("interpretation") or res.get("interpretation") or []).lower()
                if '"h"' in interp or '"hh"' in interp or "high" in interp:
                    flag = "High"
                elif '"l"' in interp or '"ll"' in interp or "low" in interp:
                    flag = "Low"
                elif nvnum is not None and rhigh is not None and nvnum > rhigh:
                    flag = "High"
                elif nvnum is not None and rlow is not None and nvnum < rlow:
                    flag = "Low"
                else:
                    flag = "Normal"

                upsert_lab(
                    conn,
                    collected_at=eff,
                    collected_date=col_date,
                    encounter_id=None,
                    facility=facility,
                    panel_name="Portal Lab Sync",
                    raw_name=node_name,
                    value_text=nvtxt,
                    value_num=nvnum,
                    unit=nunit,
                    ref_range_text=rr_txt,
                    ref_low=rlow,
                    ref_high=rhigh,
                    flag=flag,
                    source_system=source_tag,
                    explicit_code=node_code,
                )
                counts["labs"] += 1

    # Persist patient profile updates conservatively (never overwrite custom names/notes)
    cur_prof_row = conn.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone()
    cur_prof = dict(cur_prof_row) if cur_prof_row else {}
    cur_name = str(cur_prof.get("full_name") or "").strip()
    use_name = discovered_patient.get("full_name") if cur_name in ("", "My HealthVault", "Local User") else cur_name
    use_dob = cur_prof.get("dob") or discovered_patient.get("dob") or ""
    use_sex = cur_prof.get("sex") or discovered_patient.get("sex") or ""
    use_h = cur_prof.get("height_inches") or discovered_height_in
    cur_alg = str(cur_prof.get("allergies") or "").strip()
    use_alg = ", ".join(allergy_names) if (allergy_names and cur_alg in ("", "None reported")) else (cur_alg or "None reported")

    if use_name or use_dob or use_h or allergy_names:
        conn.execute(
            """
            INSERT INTO patient_profile (
                id, full_name, dob, sex, height_display, height_inches, allergies, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                full_name = COALESCE(NULLIF(excluded.full_name, ''), patient_profile.full_name),
                dob = COALESCE(NULLIF(excluded.dob, ''), patient_profile.dob),
                sex = COALESCE(NULLIF(excluded.sex, ''), patient_profile.sex),
                height_display = COALESCE(NULLIF(excluded.height_display, ''), patient_profile.height_display),
                height_inches = COALESCE(excluded.height_inches, patient_profile.height_inches),
                allergies = COALESCE(NULLIF(excluded.allergies, ''), patient_profile.allergies),
                updated_at = excluded.updated_at
            """,
            (use_name or "My HealthVault", use_dob, use_sex, _format_height(use_h), use_h, use_alg, now_iso),
        )

    # Insert merged clinic vitals rows
    eff_height = use_h
    for (_fac, _ts16), b in sorted(vitals_buckets.items(), key=lambda kv: kv[0][1]):
        has_data = any(b.get(k) is not None for k in ("systolic_mmhg", "diastolic_mmhg", "weight_lbs", "pulse_bpm", "bmi", "spo2_pct", "temp_f"))
        if not has_data:
            continue
        rec_at = b["recorded_at"]
        vfac = b["facility"]
        vid = "vit_" + hashlib.sha256(f"{rec_at[:16]}|{vfac}".encode()).hexdigest()[:12]
        w_lbs = b.get("weight_lbs")
        h_val = b.get("height_in") or eff_height
        bmi = b.get("bmi")
        if bmi is None and w_lbs and h_val and h_val > 0:
            bmi = round((w_lbs / (h_val * h_val)) * 703.0, 1)
        conn.execute(
            """
            INSERT OR REPLACE INTO vitals (
                vital_id, recorded_at, encounter_id, facility, systolic_mmhg, diastolic_mmhg,
                pulse_bpm, weight_lbs, weight_note, height_in, bmi, spo2_pct, temp_f, resp_rate, notes
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vid, rec_at, vfac, b.get("systolic_mmhg"), b.get("diastolic_mmhg"),
                b.get("pulse_bpm"), w_lbs, f"{w_lbs:g} lbs" if w_lbs else None,
                h_val, bmi, b.get("spo2_pct"), b.get("temp_f"), b.get("resp_rate"),
                f"Imported via {source_tag}",
            ),
        )
        counts["vitals"] += 1

    compute_derived_biomarkers(conn)
    auto_seed_goals(conn)
    auto_seed_insights(conn)

    conn.execute(
        "INSERT INTO sync_log (synced_at, source_portal, method, records_added, notes) VALUES (?, ?, ?, ?, ?)",
        (now_iso, ", ".join(conn_names.values()) or "Mere / FHIR Sync", source_tag, sum(counts.values()), str(json_path.name)),
    )
    conn.commit()
    return counts


def import_mere_export(conn: sqlite3.Connection, mere_path: Path) -> dict[str, int]:
    """Explicit alias for Mere Medical JSON backup imports."""
    return import_mere_or_fhir(conn, mere_path)


def import_fhir_bundle(conn: sqlite3.Connection, fhir_path: Path) -> int:
    """Import a SMART-on-FHIR R4/DSTU2 Bundle or Mere Medical export, returning total records added."""
    counts = import_mere_or_fhir(conn, fhir_path)
    return sum(counts.values())


def import_any_path(conn: sqlite3.Connection, target: Path) -> dict[str, Any]:
    """Auto-detect and import any supported file (`.json` Mere/FHIR/Intake, `.xml` C-CDA, `.csv` CGM) or folder."""
    files = (
        sorted(p for p in target.iterdir() if p.is_file() and not p.name.startswith("."))
        if target.is_dir()
        else [target]
    )
    results: dict[str, Any] = {}
    for f in files:
        ext = f.suffix.lower()
        if ext == ".xml":
            results[f.name] = {"format": "ccda_xml", "imported": import_ccda_xml(conn, f)}
        elif ext == ".csv":
            results[f.name] = {"format": "cgm_csv", "imported": import_cgm_csv(conn, f)}
        elif ext == ".json":
            sample = json.loads(f.read_text(encoding="utf-8"))
            if is_mere_export(sample):
                results[f.name] = {"format": "mere_medical_json", "imported": import_mere_or_fhir(conn, f)}
            elif is_fhir_payload(sample):
                results[f.name] = {"format": "fhir_json", "imported": import_mere_or_fhir(conn, f)}
            else:
                results[f.name] = {"format": "structured_json", "imported": import_structured_json(conn, f)}
    return results


def import_ccda_xml(conn: sqlite3.Connection, xml_path: Path) -> int:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    ns = {"cda": "urn:hl7-org:v3"}
    org_el = root.find(".//cda:custodian//cda:name", ns)
    facility = org_el.text.strip() if org_el is not None and org_el.text else "C-CDA Portal Export"
    added = 0
    for sec in root.findall(".//cda:section", ns):
        tmpl_oids = [t.attrib.get("root", "") for t in sec.findall("cda:templateId", ns)]
        if not any(oid.startswith("2.16.840.1.113883.10.20.22.2.3") for oid in tmpl_oids):
            continue
        for org in sec.findall(".//cda:organizer", ns):
            org_code = org.find("cda:code", ns)
            panel = org_code.attrib.get("displayName", "C-CDA Lab Panel") if org_code is not None else "C-CDA Lab Panel"
            for obs in org.findall(".//cda:observation", ns):
                code_el = obs.find("cda:code", ns)
                val_el = obs.find("cda:value", ns)
                eff_el = obs.find("cda:effectiveTime", ns)
                if code_el is None or val_el is None:
                    continue
                raw_name = code_el.attrib.get("displayName") or code_el.attrib.get("code") or "Lab"
                raw_t = eff_el.attrib.get("value", "") if eff_el is not None else ""
                if len(raw_t) >= 8 and raw_t[:8].isdigit():
                    col_date = f"{raw_t[:4]}-{raw_t[4:6]}-{raw_t[6:8]}"
                    col_at = f"{col_date}T{raw_t[8:10] or '08'}:{raw_t[10:12] or '00'}:00"
                else:
                    col_date = datetime.now().strftime("%Y-%m-%d")
                    col_at = datetime.now().isoformat(timespec="seconds")
                val_attr = val_el.attrib.get("value")
                unit = val_el.attrib.get("unit", "")
                if val_attr is not None:
                    vnum = _parse_float(val_attr)
                    vtxt = f"{val_attr} {unit}".strip()
                else:
                    vtxt = (val_el.text or "").strip()
                    vnum = _parse_float(vtxt)
                if not vtxt:
                    continue
                interp_el = obs.find("cda:interpretationCode", ns)
                ic = (interp_el.attrib.get("code", "N") if interp_el is not None else "N").upper()
                flag = "High" if ic in ("H", "HH", "A") else ("Low" if ic in ("L", "LL") else "Normal")
                rr_el = obs.find(".//cda:referenceRange//cda:text", ns)
                rr_txt = rr_el.text.strip() if rr_el is not None and rr_el.text else ""
                upsert_lab(
                    conn,
                    collected_at=col_at,
                    collected_date=col_date,
                    encounter_id=None,
                    facility=facility,
                    panel_name=panel,
                    raw_name=raw_name,
                    value_text=vtxt,
                    value_num=vnum,
                    unit=unit,
                    ref_range_text=rr_txt,
                    flag=flag,
                    source_system="ccda_xml",
                )
                added += 1
    compute_derived_biomarkers(conn)
    auto_seed_goals(conn)
    auto_seed_insights(conn)
    conn.commit()
    return added


def import_cgm_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    """Universal CGM CSV importer for Abbott Lingo, Dexcom Clarity / Stelo / G7, and FreeStyle Libre."""
    raw_rows: list[tuple[str, float | None, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        lines = [ln for ln in f if ln.strip()]

    # Find actual header line (Libre/Clarity sometimes place metadata rows on lines 1-2)
    header_idx = 0
    for idx, ln in enumerate(lines[:10]):
        low = ln.lower()
        if ("timestamp" in low or "time" in low) and ("glucose" in low or "mg/dl" in low):
            header_idx = idx
            break

    rdr = csv.reader(lines[header_idx:])
    headers = [h.strip().lower() for h in next(rdr, [])]
    ts_col = next((i for i, h in enumerate(headers) if "timestamp" in h or "device timestamp" in h or h == "time"), 0)
    val_col = next((i for i, h in enumerate(headers) if "glucose" in h or "mg/dl" in h or "historic glucose" in h), 1)

    for row in rdr:
        if len(row) <= max(ts_col, val_col):
            continue
        ts = row[ts_col].strip()
        val_s = row[val_col].strip()
        if not ts or not val_s:
            continue
        # Normalize timestamps (YYYY-MM-DD HH:MM:SS or YYYY-MM-DDTHH:MM:SS or MM-DD-YYYY HH:MM)
        ts_norm = ts.replace("T", " ")
        if re.match(r"^\d{2}[-/]\d{2}[-/]\d{4}", ts_norm):
            parts = re.split(r"[-/\s:]+", ts_norm)
            if len(parts) >= 5:
                ts_norm = f"{parts[2]}-{parts[0]}-{parts[1]} {parts[3].zfill(2)}:{parts[4].zfill(2)}:00"
        if not re.match(r"^\d{4}-\d{2}-\d{2}", ts_norm):
            continue
        low_v = val_s.lower()
        if "out of range" in low_v or low_v in ("high", "hi", ">200", ">250", ">400"):
            num = 210.0 if ("high" in low_v or "hi" in low_v) else None
        elif low_v in ("low", "lo", "<55", "<40", "<70"):
            num = 54.0
        else:
            num = _parse_float(val_s)
        raw_rows.append((ts_norm, num, val_s))

    raw_rows.sort(key=lambda x: x[0])
    batch = []
    n_total = len(raw_rows)
    for i, (ts, num, val_s) in enumerate(raw_rows):
        if num is None:
            near = None
            for dist in range(1, 25):
                if i - dist >= 0 and raw_rows[i - dist][1] is not None:
                    near = raw_rows[i - dist][1]
                    break
                if i + dist < n_total and raw_rows[i + dist][1] is not None:
                    near = raw_rows[i + dist][1]
                    break
            if near is not None and near < 80.0:
                mgdl, flag = 54.0, "oor_low"
            else:
                mgdl, flag = 205.0, "oor_high"
        else:
            mgdl = num
            flag = "oor_high" if mgdl > 200 and "out" in val_s.lower() else ("oor_low" if mgdl < 55 else "in_window")
        r_date = ts[:10]
        hr = int(ts[11:13]) if len(ts) >= 13 and ts[11:13].isdigit() else 12
        batch.append((ts, r_date, hr, mgdl, flag, val_s, csv_path.name))

    conn.executemany(
        """
        INSERT OR REPLACE INTO cgm_readings (
            reading_ts, reading_date, hour_local, glucose_mgdl, status_flag, raw_value, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        batch,
    )
    conn.execute(
        "INSERT INTO sync_log (synced_at, source_portal, method, records_added, notes) VALUES (?, ?, ?, ?, ?)",
        (datetime.now().isoformat(timespec="seconds"), "CGM CSV Import", "import_cgm_csv", len(batch), csv_path.name),
    )
    conn.commit()
    return len(batch)


# Backward-compatible alias
import_lingo_csv = import_cgm_csv


# ---------------------------------------------------------------------------
# Analytics & Snapshot Builder
# ---------------------------------------------------------------------------


def build_cgm_analytics(conn: sqlite3.Connection) -> dict[str, Any] | None:
    rows = conn.execute(
        "SELECT reading_ts, reading_date, hour_local, glucose_mgdl, status_flag FROM cgm_readings ORDER BY reading_ts ASC"
    ).fetchall()
    if not rows:
        return None
    days = sorted({r["reading_date"] for r in rows})
    last_date = datetime.strptime(days[-1], "%Y-%m-%d")
    cut_7 = (last_date - timedelta(days=6)).strftime("%Y-%m-%d")
    cut_14 = (last_date - timedelta(days=13)).strftime("%Y-%m-%d")
    cut_30 = (last_date - timedelta(days=29)).strftime("%Y-%m-%d")

    def calc_window(subset: list[sqlite3.Row]) -> dict[str, Any]:
        if not subset:
            return {}
        vals = [float(r["glucose_mgdl"]) for r in subset]
        mean_v = statistics.mean(vals)
        sd_v = statistics.stdev(vals) if len(vals) > 1 else 0.0
        n = len(subset)
        tir_180 = sum(1 for r in subset if r["status_flag"] == "in_window" and 70 <= r["glucose_mgdl"] <= 180)
        tir_140 = sum(1 for r in subset if r["status_flag"] == "in_window" and 70 <= r["glucose_mgdl"] <= 140)
        oor_hi = sum(1 for r in subset if r["status_flag"] == "oor_high")
        return {
            "count": n,
            "mean": round(mean_v, 1),
            "gmi": round(3.31 + 0.02392 * mean_v, 2),
            "cv": round((sd_v / mean_v) * 100.0, 1) if mean_v else 0.0,
            "tir180": round(100.0 * tir_180 / n, 1),
            "tir140": round(100.0 * tir_140 / n, 1),
            "oorHighPct": round(100.0 * oor_hi / n, 1),
        }

    sub_7 = [r for r in rows if r["reading_date"] >= cut_7]
    sub_14 = [r for r in rows if r["reading_date"] >= cut_14]
    sub_30 = [r for r in rows if r["reading_date"] >= cut_30]

    by_week: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        dt = datetime.strptime(r["reading_date"], "%Y-%m-%d")
        wk_mon = (dt - timedelta(days=dt.weekday())).strftime("%Y-%m-%d")
        by_week.setdefault(wk_mon, []).append(r)

    weekly = []
    for wk in sorted(by_week.keys()):
        st = calc_window(by_week[wk])
        lbl = datetime.strptime(wk, "%Y-%m-%d").strftime("%b %d")
        weekly.append({"week": lbl, "mean": st["mean"], "gmi": st["gmi"], "tir180": st["tir180"], "tir140": st["tir140"], "target": 115})

    agp = []
    labels_2h = ["12a", "2a", "4a", "6a", "8a", "10a", "12p", "2p", "4p", "6p", "8p", "10p"]
    for b in range(12):
        h1, h2 = b * 2, b * 2 + 1
        v30 = sorted([float(r["glucose_mgdl"]) for r in sub_30 if r["hour_local"] in (h1, h2)])
        v7 = sorted([float(r["glucose_mgdl"]) for r in sub_7 if r["hour_local"] in (h1, h2)])
        med30 = round(statistics.median(v30), 0) if v30 else 115
        p90_30 = round(v30[int(0.9 * (len(v30) - 1))], 0) if v30 else 140
        med7 = round(statistics.median(v7), 0) if v7 else med30
        agp.append({"hour": labels_2h[b], "median30d": med30, "p90_30d": p90_30, "median7d": med7, "tightCap": 140})

    return {
        "totalReadings": len(rows),
        "activeDays": len(days),
        "firstDate": days[0],
        "lastDate": days[-1],
        "latestReading": {"ts": rows[-1]["reading_ts"], "mgdl": round(float(rows[-1]["glucose_mgdl"]), 0)},
        "statsAll": calc_window(rows),
        "stats30d": calc_window(sub_30),
        "stats14d": calc_window(sub_14),
        "stats7d": calc_window(sub_7),
        "weeklySeries": weekly,
        "agpSeries": agp,
    }


def update_goal_target(
    conn: sqlite3.Connection,
    metric_code: str,
    phase1_target: float | None = None,
    optimal_target: float | None = None,
    target_date: str | None = None,
) -> bool:
    row = conn.execute("SELECT * FROM health_goals WHERE metric_code = ?", (metric_code,)).fetchone()
    if not row:
        return False
    p1 = phase1_target if phase1_target is not None else row["phase1_target"]
    opt = optimal_target if optimal_target is not None else row["optimal_target"]
    tdate = target_date if target_date is not None else row["target_date"]
    conn.execute(
        "UPDATE health_goals SET phase1_target = ?, optimal_target = ?, target_date = ? WHERE metric_code = ?",
        (p1, opt, tdate, metric_code),
    )
    conn.commit()
    return True


def build_vault_snapshot(conn: sqlite3.Connection) -> dict[str, Any]:
    profile = dict(conn.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone() or {})
    latest_labs = [dict(r) for r in conn.execute("SELECT * FROM v_latest_labs").fetchall()]
    all_labs = [dict(r) for r in conn.execute("SELECT * FROM v_lab_trends").fetchall()]
    vitals = [dict(r) for r in conn.execute("SELECT * FROM v_vitals_history").fetchall()]
    regimen = [dict(r) for r in conn.execute("SELECT * FROM v_active_regimen").fetchall()]
    appointments = [dict(r) for r in conn.execute("SELECT * FROM v_upcoming_appointments").fetchall()]
    encounters = [dict(r) for r in conn.execute("SELECT * FROM v_encounter_timeline").fetchall()]
    goals = [dict(r) for r in conn.execute("SELECT * FROM v_goal_progress").fetchall()]
    insights = [dict(r) for r in conn.execute("SELECT * FROM clinical_insights ORDER BY sort_order ASC").fetchall()]
    syncs = [dict(r) for r in conn.execute("SELECT * FROM sync_log ORDER BY sync_id DESC LIMIT 10").fetchall()]

    by_code = {r["canonical_code"]: r for r in latest_labs}
    goal_by_code = {g["metric_code"]: g for g in goals}
    latest_vital = vitals[0] if vitals else {}
    prev_vital = vitals[1] if len(vitals) > 1 else {}

    vitals_asc = list(reversed(vitals))
    weight_goal = goal_by_code.get("weight_lbs") or {}
    weight_series = [
        {
            "date": v["recorded_at"][:10],
            "label": v["recorded_at"][5:10],
            "weight": round(float(v["weight_lbs"]), 1),
            "bmi": round(float(v["bmi"]), 1) if v.get("bmi") else None,
            "phase1": weight_goal.get("phase1_target", 185.0),
            "optimal": weight_goal.get("optimal_target", 175.0),
        }
        for v in vitals_asc
        if v.get("weight_lbs") is not None
    ]

    bp_series = [
        {
            "date": v["recorded_at"][:10],
            "label": v["recorded_at"][5:10],
            "systolic": v["systolic_mmhg"],
            "diastolic": v["diastolic_mmhg"],
            "pulse": v["pulse_bpm"],
        }
        for v in vitals_asc
        if v.get("systolic_mmhg") is not None
    ]

    # Dynamic Glycemic progression across all lab collection dates
    gluc_dates = sorted({r["collected_date"] for r in all_labs if r["canonical_code"] in ("glucose", "eag", "glucose_poc") and r["value_num"] is not None})
    glycemic_series = []
    gluc_target = float((goal_by_code.get("glucose") or {}).get("phase1_target", 115.0))
    for d in gluc_dates:
        day_rows = {r["canonical_code"]: r for r in all_labs if r["collected_date"] == d and r["value_num"] is not None}
        g_val = (day_rows.get("glucose") or day_rows.get("glucose_poc") or day_rows.get("eag") or {}).get("value_num")
        e_val = (day_rows.get("eag") or by_code.get("eag") or {}).get("value_num") or (by_code.get("eag") or {}).get("latest_num") or g_val
        if g_val is not None:
            glycemic_series.append({
                "stage": d[5:],
                "glucose": round(float(g_val), 0),
                "eag": round(float(e_val), 0) if e_val is not None else round(float(g_val), 0),
                "target": gluc_target,
            })
    if glycemic_series:
        glycemic_series.append({"stage": "90d Goal", "glucose": gluc_target, "eag": 126, "target": gluc_target})

    lipid_codes = ["chol_total", "non_hdl_c", "ldl_c", "triglycerides", "hdl_c", "apob"]
    lipid_defaults = {"chol_total": (195.0, 180.0), "non_hdl_c": (140.0, 130.0), "ldl_c": (115.0, 100.0), "triglycerides": (150.0, 100.0), "hdl_c": (40.0, 50.0), "apob": (90.0, 80.0)}
    short_names = {"chol_total": "Total Chol", "non_hdl_c": "Non-HDL", "ldl_c": "LDL-C", "triglycerides": "Triglyc.", "hdl_c": "HDL-C ↑", "apob": "ApoB"}
    lipid_series = []
    for lc in lipid_codes:
        lr = by_code.get(lc)
        gr = goal_by_code.get(lc)
        dp1, dopt = lipid_defaults[lc]
        lipid_series.append({
            "code": lc,
            "metric": short_names[lc],
            "current": round(float(lr["latest_num"]), 0) if lr and lr.get("latest_num") is not None else 0,
            "phase1": float(gr["phase1_target"]) if gr else dp1,
            "optimal": float(gr["optimal_target"]) if gr else dopt,
            "pending": lr is None,
        })

    return {
        "generatedAt": datetime.now().strftime("%Y-%m-%d %I:%M %p"),
        "profile": profile,
        "cgm": build_cgm_analytics(conn),
        "insights": insights,
        "kpis": {
            "hba1c": by_code.get("hba1c"),
            "eag": by_code.get("eag"),
            "glucose": by_code.get("glucose"),
            "ldl_c": by_code.get("ldl_c"),
            "triglycerides": by_code.get("triglycerides"),
            "hdl_c": by_code.get("hdl_c"),
            "non_hdl_c": by_code.get("non_hdl_c"),
            "egfr": by_code.get("egfr"),
            "tsh": by_code.get("tsh"),
            "vitamin_d": by_code.get("vitamin_d"),
            "psa": by_code.get("psa"),
            "latestVital": latest_vital,
            "prevVital": prev_vital,
        },
        "goals": goals,
        "charts": {
            "weightSeries": weight_series,
            "bpSeries": bp_series,
            "glycemicSeries": glycemic_series,
            "lipidSeries": lipid_series,
        },
        "latestLabs": latest_labs,
        "allLabs": all_labs,
        "vitals": vitals,
        "regimen": regimen,
        "appointments": appointments,
        "encounters": encounters,
        "syncLog": syncs,
    }


# ---------------------------------------------------------------------------
# 1-Page Printable Doctor Sheet & Dashboard Bundle Renderer
# ---------------------------------------------------------------------------


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val))


def render_doctor_sheet_html(snap: dict[str, Any]) -> str:
    p = snap.get("profile") or {}
    v = (snap.get("kpis") or {}).get("latestVital") or {}
    active_meds = [m for m in snap.get("regimen", []) if m["status"] == "active"]
    appts = snap.get("appointments", [])
    next_appt = appts[0] if appts else {}
    insights = snap.get("insights", [])
    cgm = snap.get("cgm")

    # Dynamically pick the 2 most informative lab panel dates (earliest baseline vs most recent panel)
    panel_dates_rows = [r["collected_date"] for r in snap.get("allLabs", [])]
    date_counts: dict[str, int] = {}
    for d in panel_dates_rows:
        date_counts[d] = date_counts.get(d, 0) + 1
    major_dates = sorted([d for d, cnt in date_counts.items() if cnt >= 3]) or sorted(date_counts.keys())
    latest_panel_dt = major_dates[-1] if major_dates else "Latest"
    prior_panel_dt = major_dates[-2] if len(major_dates) >= 2 else None

    prior_map: dict[str, str] = {}
    latest_panel_map: dict[str, str] = {}
    for r in snap.get("allLabs", []):
        if prior_panel_dt and r["collected_date"] == prior_panel_dt and r["canonical_code"] not in prior_map:
            prior_map[r["canonical_code"]] = r["value_text"]
        if r["collected_date"] == latest_panel_dt and r["canonical_code"] not in latest_panel_map:
            latest_panel_map[r["canonical_code"]] = r["value_text"]

    priority_codes = [
        "hba1c", "eag", "glucose", "chol_total", "ldl_c", "hdl_c", "triglycerides", "non_hdl_c",
        "apob", "lpa", "hs_crp", "creatinine", "egfr", "uacr", "bun", "alt", "ast", "alk_phos",
        "tsh", "vitamin_d", "psa", "testosterone_total", "hemoglobin", "wbc", "platelets",
    ]
    by_code = {r["canonical_code"]: r for r in snap.get("latestLabs", [])}
    lab_rows_html = []
    for code in priority_codes:
        row = by_code.get(code)
        if not row:
            continue
        flag = row["flag"]
        cls = "flag-high" if flag == "High" else ("flag-low" if flag == "Low" else "flag-ok")
        p_val = prior_map.get(code, "—") if prior_panel_dt else "—"
        c_val = latest_panel_map.get(code, row["latest_value_text"])
        prior_td = f"<td class='mono'>{_esc(p_val)}</td>" if prior_panel_dt else ""
        lab_rows_html.append(
            f"<tr><td><strong>{_esc(row['canonical_label'])}</strong></td>"
            f"{prior_td}<td class='mono'><strong>{_esc(c_val)}</strong></td>"
            f"<td class='muted'>{_esc(row['ref_range_text'])}</td>"
            f"<td><span class='badge {cls}'>{_esc(flag)}</span></td></tr>"
        )

    med_rows_html = [
        f"<tr><td><span class='tag'>{_esc(m['kind'][:4].upper())}</span> <strong>{_esc(m['name'])}</strong></td>"
        f"<td>{_esc(m['dose'])} {_esc(m['timing_instructions'])}</td>"
        f"<td class='muted'>{_esc(m['purpose'])}</td></tr>"
        for m in active_meds
    ] or ["<tr><td colspan='3' class='muted'>None recorded</td></tr>"]

    insight_html = [
        f"<div class='callout'><strong>{_esc(ins['title'])}:</strong> {_esc(ins['what_is_happening'])}"
        + (f"<br/><em>Questions for Physician:</em> {_esc(ins['doctor_questions'])}" if ins.get("doctor_questions") else "")
        + "</div>"
        for ins in insights[:3]
    ]
    if cgm:
        insight_html.insert(
            0,
            f"<div class='callout'><strong>CGM Summary ({cgm['totalReadings']:,} readings · {cgm['firstDate']} to {cgm['lastDate']}):</strong> "
            f"14-day Mean <strong>{cgm['stats14d'].get('mean')} mg/dL</strong> (GMI <strong>{cgm['stats14d'].get('gmi')}%</strong>), "
            f"Time-in-Range (70-180) <strong>{cgm['stats14d'].get('tir180')}%</strong>.</div>",
        )

    prior_th = f"<th>{_esc(prior_panel_dt)}</th>" if prior_panel_dt else ""
    visit_subtitle = (
        f"Prepared for {next_appt.get('facility', 'Physician Review')} ({next_appt.get('scheduled_date', '')})"
        if next_appt
        else f"Generated {snap['generatedAt']}"
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Clinical Summary — {_esc(p.get('full_name', 'Patient'))}</title>
  <style>
    :root {{ --ink:#0f172a; --muted:#475569; --line:#cbd5e1; --soft:#f8fafc; --accent:#0f766e; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; padding:24px; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; color:var(--ink); background:#e2e8f0; font-size:12px; line-height:1.38; }}
    .toolbar {{ max-width:8.5in; margin:0 auto 12px; display:flex; justify-content:space-between; align-items:center; }}
    .btn {{ background:var(--accent); color:#fff; border:0; border-radius:6px; padding:8px 14px; font-weight:600; cursor:pointer; }}
    .sheet {{ max-width:8.5in; margin:0 auto; background:#fff; padding:0.4in 0.46in; border-radius:8px; box-shadow:0 10px 30px rgba(15,23,42,.12); }}
    header {{ display:flex; justify-content:space-between; border-bottom:2px solid var(--ink); padding-bottom:8px; margin-bottom:10px; }}
    h1 {{ margin:0; font-size:18px; }}
    h2 {{ margin:10px 0 5px; font-size:11.5px; text-transform:uppercase; letter-spacing:.05em; color:var(--accent); border-bottom:1px solid var(--line); padding-bottom:2px; }}
    .meta-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:6px; background:var(--soft); border:1px solid var(--line); border-radius:6px; padding:7px 10px; margin-bottom:8px; }}
    .meta-item span {{ display:block; font-size:10px; color:var(--muted); text-transform:uppercase; }}
    .two-col {{ display:grid; grid-template-columns:1.25fr 1fr; gap:12px; align-items:start; }}
    table {{ width:100%; border-collapse:collapse; font-size:11px; }}
    th, td {{ text-align:left; padding:3px 5px; border-bottom:1px solid #e2e8f0; vertical-align:top; }}
    th {{ font-size:10px; text-transform:uppercase; color:var(--muted); background:var(--soft); }}
    .mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:10.5px; }}
    .muted {{ color:var(--muted); }}
    .badge {{ display:inline-block; padding:1px 5px; border-radius:4px; font-size:9.5px; font-weight:700; }}
    .flag-high {{ background:#fef2f2; color:#b91c1c; }} .flag-low {{ background:#fffbeb; color:#b45309; }} .flag-ok {{ background:#f0fdf4; color:#15803d; }}
    .tag {{ display:inline-block; padding:0 4px; border-radius:3px; background:#e2e8f0; font-size:9.5px; font-weight:700; }}
    .callout {{ background:var(--soft); border-left:3px solid var(--accent); padding:6px 8px; font-size:11px; margin-top:6px; }}
    @media print {{ body {{ background:#fff; padding:0; }} .toolbar {{ display:none; }} .sheet {{ box-shadow:none; padding:0.25in 0.3in; max-width:100%; }} }}
  </style>
</head>
<body>
  <div class="toolbar">
    <div><strong>HealthVault 1-Page Physician Handout</strong></div>
    <button class="btn" onclick="window.print()">Print / Save as 1-Page PDF</button>
  </div>
  <div class="sheet">
    <header>
      <div>
        <h1>{_esc(p.get('full_name', 'Patient'))} — Longitudinal Lab &amp; Clinical Summary</h1>
        <div class="muted">{_esc(visit_subtitle)}</div>
      </div>
      <div style="text-align:right">
        <div><strong>DOB:</strong> {_esc(p.get('dob') or '—')} {_esc('(' + p['sex'] + ')' if p.get('sex') else '')}</div>
        <div class="muted"><strong>Allergies:</strong> {_esc(p.get('allergies') or 'None reported')}</div>
      </div>
    </header>
    <div class="meta-grid">
      <div class="meta-item"><span>Latest HbA1c</span><strong>{_esc((by_code.get('hba1c') or {}).get('latest_value_text', '—'))}</strong></div>
      <div class="meta-item"><span>Latest BP</span><strong>{_esc(v.get('bp_display') or '—')}</strong></div>
      <div class="meta-item"><span>Weight / Height</span><strong>{_esc(str(v.get('weight_lbs') or '—'))} lbs {_esc('/ ' + p['height_display'] if p.get('height_display') else '')}</strong></div>
      <div class="meta-item"><span>Tobacco Status</span><strong>{_esc(p.get('smoking_status') or '—')}</strong></div>
    </div>
    <div class="two-col">
      <div>
        <h2>Key Laboratory Biomarkers ({_esc(latest_panel_dt)})</h2>
        <table>
          <thead><tr><th>Biomarker</th>{prior_th}<th>{_esc(latest_panel_dt)}</th><th>Ref Range</th><th>Flag</th></tr></thead>
          <tbody>{''.join(lab_rows_html)}</tbody>
        </table>
      </div>
      <div>
        <h2>Clinical Insights &amp; Discussion Points</h2>
        {''.join(insight_html) or "<div class='muted'>Import labs to generate clinical summary notes.</div>"}
        <h2>Active Medications &amp; Supplements</h2>
        <table>
          <thead><tr><th>Item</th><th>Dose &amp; Timing</th><th>Purpose</th></tr></thead>
          <tbody>{''.join(med_rows_html)}</tbody>
        </table>
      </div>
    </div>
  </div>
</body>
</html>"""


def _find_app_bundle() -> Path | None:
    candidates = [
        Path(os.environ["HEALTH_VAULT_APP_HTML"]) if "HEALTH_VAULT_APP_HTML" in os.environ else None,
        REPO_ROOT / "web" / "dist" / "app.html",
        REPO_ROOT.parent / "plugin" / "web" / "dist" / "app.html",
    ]
    for c in candidates:
        if c and c.exists():
            return c
    return None


def render_exports(conn: sqlite3.Connection) -> dict[str, str]:
    ensure_dirs()
    snap = build_vault_snapshot(conn)
    dash_path = EXPORTS_DIR / "dashboard.html"
    doc_path = EXPORTS_DIR / "doctor_visit_sheet.html"
    doc_path.write_text(render_doctor_sheet_html(snap), encoding="utf-8")
    _safe_chmod(doc_path, 0o600)

    paths = {"dashboard": str(dash_path), "doctor_sheet": str(doc_path)}
    bundle = _find_app_bundle()
    if bundle:
        app_html = bundle.read_text(encoding="utf-8")
        inject = (
            "<script>window.__HEALTH_VAULT_STANDALONE__ = "
            + json.dumps({"mode": "dashboard", "activeTab": "overview", "snapshot": snap, "exports": paths}).replace("</", "<\\/")
            + ";</script>\n  <script>"
        )
        dash_path.write_text(app_html.replace("  <script>", inject, 1), encoding="utf-8")
    else:
        dash_path.write_text(render_doctor_sheet_html(snap), encoding="utf-8")
    _safe_chmod(dash_path, 0o600)
    return paths


# ---------------------------------------------------------------------------
# Fictional Demo Seeder (Zero Real PII — For Testing Layout Before Upload)
# ---------------------------------------------------------------------------


def seed_fictional_demo(conn: sqlite3.Connection) -> dict[str, int]:
    demo_payload = {
        "facility": "Sample Metro Diagnostics (Demo Data)",
        "source_system": "synthetic_demo",
        "profile": {
            "full_name": "Alex Rivera (Sample Demo)",
            "dob": "1982-04-18",
            "sex": "Male",
            "height_inches": 71,
            "allergies": "NKDA",
            "smoking_status": "Former Smoker",
        },
        "vitals": [
            {"recorded_at": "2026-06-10T09:00:00", "systolic_mmhg": 136, "diastolic_mmhg": 86, "pulse_bpm": 78, "weight_lbs": 224.0},
            {"recorded_at": "2026-09-15T09:00:00", "systolic_mmhg": 126, "diastolic_mmhg": 82, "pulse_bpm": 74, "weight_lbs": 216.5},
            {"recorded_at": "2026-11-20T09:00:00", "systolic_mmhg": 119, "diastolic_mmhg": 77, "pulse_bpm": 70, "weight_lbs": 211.0},
        ],
        "labs": [
            {"collected_date": "2026-06-10", "panel_name": "Metabolic", "name": "Hemoglobin A1c", "value": 6.4, "unit": "%", "ref_range": "< 5.7 %", "flag": "High"},
            {"collected_date": "2026-06-10", "panel_name": "Metabolic", "name": "Glucose", "value": 132, "unit": "mg/dL", "ref_range": "70 - 99 mg/dL", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Metabolic", "name": "Hemoglobin A1c", "value": 5.9, "unit": "%", "ref_range": "< 5.7 %", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Metabolic", "name": "Glucose", "value": 106, "unit": "mg/dL", "ref_range": "70 - 99 mg/dL", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Lipids", "name": "Total Cholesterol", "value": 212, "unit": "mg/dL", "ref_range": "< 200 mg/dL", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Lipids", "name": "LDL Cholesterol", "value": 134, "unit": "mg/dL", "ref_range": "< 100 mg/dL", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Lipids", "name": "HDL Cholesterol", "value": 44, "unit": "mg/dL", "ref_range": ">= 40 mg/dL", "flag": "Normal"},
            {"collected_date": "2026-11-20", "panel_name": "Lipids", "name": "Triglycerides", "value": 168, "unit": "mg/dL", "ref_range": "< 150 mg/dL", "flag": "High"},
            {"collected_date": "2026-11-20", "panel_name": "Kidney", "name": "eGFR", "value": 96, "unit": "mL/min/1.73m2", "ref_range": ">= 60", "flag": "Normal"},
            {"collected_date": "2026-11-20", "panel_name": "Thyroid", "name": "TSH", "value": 1.8, "unit": "mIU/L", "ref_range": "0.40 - 4.50", "flag": "Normal"},
            {"collected_date": "2026-11-20", "panel_name": "Vitamins", "name": "Vitamin D, 25-OH", "value": 24, "unit": "ng/mL", "ref_range": "30 - 100 ng/mL", "flag": "Low"},
        ],
        "medications": [
            {"name": "Vitamin D3 2,000 IU", "kind": "supplement", "status": "active", "dose": "2,000 IU", "timing_instructions": "With breakfast", "purpose": "Vitamin D repletion"},
            {"name": "Omega-3 Fish Oil", "kind": "supplement", "status": "active", "dose": "2 g EPA/DHA", "timing_instructions": "With dinner", "purpose": "Triglyceride & cardiovascular support"},
        ],
        "appointments": [
            {"scheduled_date": "2027-02-15", "status": "upcoming", "facility": "Primary Care Clinic (Demo)", "visit_type": "90-Day Lab Recheck", "prep_instructions": "10-12 hr overnight water-only fast."},
        ],
    }
    tmp = IMPORTS_DIR / "_synthetic_demo.json"
    ensure_dirs()
    tmp.write_text(json.dumps(demo_payload, indent=2), encoding="utf-8")
    counts = import_structured_json(conn, tmp)
    tmp.unlink(missing_ok=True)
    return counts


# ---------------------------------------------------------------------------
# Built-In Local Web Server (For Docker & Browser-Only Mode)
# ---------------------------------------------------------------------------


def serve_http(host: str = "127.0.0.1", port: int = 8765) -> None:
    conn = connect_db(read_only=False)
    init_db(conn)
    render_exports(conn)
    conn.close()

    class VaultHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, data: Any, status: int = 200) -> None:
            raw = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            p = self.path.split("?")[0]
            if p in ("/", "/index.html", "/dashboard.html"):
                c = connect_db(read_only=False)
                paths = render_exports(c)
                c.close()
                body = Path(paths["dashboard"]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            elif p in ("/doctor_visit_sheet.html", "/doctor-sheet"):
                c = connect_db(read_only=False)
                paths = render_exports(c)
                c.close()
                body = Path(paths["doctor_sheet"]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            elif p == "/api/snapshot":
                c = connect_db(read_only=True)
                snap = build_vault_snapshot(c)
                c.close()
                self._send_json({"mode": "dashboard", "activeTab": "overview", "snapshot": snap})
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            c = connect_db(read_only=False)
            init_db(c)
            if self.path == "/api/checkin":
                now_iso = datetime.now().isoformat(timespec="seconds")
                w = _parse_float(body.get("weight_lbs"))
                sys_bp = body.get("systolic_mmhg")
                dia_bp = body.get("diastolic_mmhg")
                gluc = _parse_float(body.get("glucose_mgdl"))
                prof = dict(c.execute("SELECT * FROM patient_profile WHERE id = 1").fetchone() or {})
                h_in = prof.get("height_inches") or 70.0
                if w is not None or sys_bp is not None:
                    bmi = round((w / (h_in * h_in)) * 703.0, 1) if w else None
                    c.execute(
                        "INSERT INTO vitals (vital_id, recorded_at, facility, systolic_mmhg, diastolic_mmhg, weight_lbs, weight_note, height_in, bmi, notes) VALUES (?, ?, 'Self Check-In', ?, ?, ?, ?, ?, ?, ?)",
                        (f"vit_{int(time.time())}", now_iso, sys_bp, dia_bp, w, f"{w:g} lbs" if w else None, h_in, bmi, "Web check-in"),
                    )
                if gluc is not None:
                    upsert_lab(
                        c, collected_at=now_iso, collected_date=now_iso[:10], encounter_id=None,
                        facility="Home Glucometer", panel_name="Home Check", raw_name="Glucose",
                        value_text=f"{gluc:g} mg/dL", value_num=gluc, unit="mg/dL", ref_range_text="70 - 115 mg/dL",
                        flag="High" if gluc > 125 else ("Low" if gluc < 70 else "Normal"), explicit_code="glucose",
                    )
                c.commit()
                paths = render_exports(c)
                snap = build_vault_snapshot(c)
                c.close()
                self._send_json({"ok": True, "mode": "dashboard", "activeTab": "overview", "snapshot": snap, "exports": paths})
            elif self.path == "/api/goal":
                ok = update_goal_target(c, body["metric_code"], _parse_float(body.get("phase1_target")), _parse_float(body.get("optimal_target")))
                paths = render_exports(c)
                snap = build_vault_snapshot(c)
                c.close()
                self._send_json({"ok": ok, "mode": "dashboard", "activeTab": "goals", "snapshot": snap, "exports": paths})
            else:
                c.close()
                self.send_error(404)

    print(f"HealthVault running at http://{host}:{port} (Vault: {VAULT_DIR})")
    ThreadingHTTPServer((host, port), VaultHandler).serve_forever()


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Open HealthVault local medical record & CGM CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="Initialize local SQLite schema and folders")
    sub.add_parser("render", help="Regenerate interactive HTML dashboard and 1-page Doctor Sheet")
    sub.add_parser("summary", help="Print full JSON vault snapshot")
    sub.add_parser("seed-demo", help="Populate synthetic demo records (Alex Rivera) to preview charts")

    p_prof = sub.add_parser("set-profile", help="Set or update patient profile")
    p_prof.add_argument("--name", required=True)
    p_prof.add_argument("--dob", default="")
    p_prof.add_argument("--sex", default="")
    p_prof.add_argument("--height-in", type=float, default=None)
    p_prof.add_argument("--allergies", default="None reported")
    p_prof.add_argument("--tobacco", default="")

    p_sql = sub.add_parser("query", help="Run a read-only SQL SELECT query")
    p_sql.add_argument("sql")

    p_any = sub.add_parser("import", help="Auto-detect and import any file (.json Mere/FHIR/Intake, .xml C-CDA, .csv CGM) or folder")
    p_any.add_argument("path", type=Path)

    p_mere = sub.add_parser("import-mere", help="Import Mere Medical (app.meremedical.co / self-hosted) JSON backup")
    p_mere.add_argument("path", type=Path)

    p_json = sub.add_parser("import-json", help="Import structured lab/vital/med/insight JSON")
    p_json.add_argument("path", type=Path)

    p_chrome = sub.add_parser("import-chrome-json", help="Alias for import-json")
    p_chrome.add_argument("path", type=Path)

    p_ccda = sub.add_parser("import-ccda", help="Import HL7 C-CDA XML portal export")
    p_ccda.add_argument("path", type=Path)

    p_fhir = sub.add_parser("import-fhir", help="Import FHIR R4/DSTU2 JSON bundle or Mere export")
    p_fhir.add_argument("path", type=Path)

    p_cgm = sub.add_parser("import-cgm", help="Import Abbott Lingo, Dexcom Stelo/G7, or Libre CGM CSV")
    p_cgm.add_argument("path", type=Path)

    p_lingo = sub.add_parser("import-lingo", help="Alias for import-cgm")
    p_lingo.add_argument("path", type=Path)

    p_srv = sub.add_parser("serve", help="Start local HTTP server for browser/Docker access")
    p_srv.add_argument("--host", default=os.environ.get("HEALTH_VAULT_HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.environ.get("HEALTH_VAULT_PORT", "8765")))

    args = parser.parse_args()

    if args.cmd == "query":
        conn = connect_db(read_only=True)
        rows = [dict(r) for r in conn.execute(args.sql).fetchall()]
        conn.close()
        print(json.dumps(rows, indent=2))
        return

    if args.cmd == "serve":
        serve_http(args.host, args.port)
        return

    conn = connect_db(read_only=False)
    init_db(conn)

    if args.cmd == "init":
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "vaultDir": str(VAULT_DIR), "db": str(DB_PATH), "exports": paths}, indent=2))
    elif args.cmd == "set-profile":
        import_structured_json_obj = {
            "profile": {
                "full_name": args.name,
                "dob": args.dob,
                "sex": args.sex,
                "height_inches": args.height_in,
                "allergies": args.allergies,
                "smoking_status": args.tobacco,
            }
        }
        tmp = IMPORTS_DIR / "_profile_set.json"
        tmp.write_text(json.dumps(import_structured_json_obj), encoding="utf-8")
        import_structured_json(conn, tmp)
        tmp.unlink(missing_ok=True)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "exports": paths}, indent=2))
    elif args.cmd == "seed-demo":
        counts = seed_fictional_demo(conn)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "seededDemo": counts, "exports": paths}, indent=2))
    elif args.cmd == "render":
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "exports": paths}, indent=2))
    elif args.cmd == "summary":
        print(json.dumps(build_vault_snapshot(conn), indent=2))
    elif args.cmd == "import":
        res = import_any_path(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": res, "exports": paths}, indent=2))
    elif args.cmd == "import-mere":
        counts = import_mere_export(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": counts, "exports": paths}, indent=2))
    elif args.cmd in ("import-json", "import-chrome-json"):
        counts = import_structured_json(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": counts, "exports": paths}, indent=2))
    elif args.cmd == "import-ccda":
        n = import_ccda_xml(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": n, "exports": paths}, indent=2))
    elif args.cmd == "import-fhir":
        counts = import_mere_or_fhir(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": counts, "exports": paths}, indent=2))
    elif args.cmd in ("import-cgm", "import-lingo"):
        n = import_cgm_csv(conn, args.path)
        paths = render_exports(conn)
        print(json.dumps({"ok": True, "imported": n, "exports": paths}, indent=2))

    conn.close()


if __name__ == "__main__":
    main()
