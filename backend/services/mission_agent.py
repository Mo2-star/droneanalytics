"""Offline, deterministic mission-requirement checks and guided chat.

This module is deliberately read-only with respect to telemetry and never
communicates with a drone. Results describe normalized, recorded samples.
"""
from __future__ import annotations

import math
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Requirements(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True, strict=True)
    objective: str = Field(min_length=1, max_length=500)
    max_altitude_m: float | None = Field(default=None, gt=0)
    max_speed_m_s: float | None = Field(default=None, gt=0)
    min_battery_pct: float | None = Field(default=None, ge=0, le=100)
    min_signal_pct: float | None = Field(default=None, ge=0, le=100)


# Do not infer missing values from positions or substitute zero for blanks.
METRICS = (
    ("max_altitude_m", "Altitude_m", "m", "max"),
    ("max_speed_m_s", "Speed_m_s", "m/s", "max"),
    ("min_battery_pct", "Battery_pct", "%", "min"),
    ("min_signal_pct", "Signal_pct", "%", "min"),
)


def numeric(row, field):
    raw = row.get(field)
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    if field in ("Battery_pct", "Signal_pct") and not 0 <= value <= 100:
        return None
    if field == "Speed_m_s" and value < 0:
        return None
    return value


def compare(requirements: Requirements, rows: list[dict], altitude_reference_confirmed: bool):
    """Compare explicitly configured limits, reporting sample coverage.

    A violation in an available sample is evidence of a mismatch; no violation
    with missing data is inconclusive, not a pass. No time weighting or
    interpolation is performed. Altitude is not compared across unknown datums.
    """
    count = len(rows)
    results = []
    for metric, field, unit, bound in METRICS:
        limit = getattr(requirements, metric)
        if limit is None:
            continue
        result = dict(metric=metric, source_field=field, unit=unit, bound=bound,
                      limit=limit, observed=None, valid_samples=0, total_samples=count,
                      violations=None, evidence=[], status="unknown", reason="no_data")
        if metric == "max_altitude_m" and not altitude_reference_confirmed:
            result["reason"] = "altitude_reference_unconfirmed"
            results.append(result)
            continue
        valid = violations = 0
        extreme = None
        evidence = []
        for idx, row in enumerate(rows, 1):
            value = numeric(row, field)
            if value is None:
                continue
            valid += 1
            if extreme is None or (value > extreme if bound == "max" else value < extreme):
                extreme = value
            if (value > limit if bound == "max" else value < limit):
                violations += 1
                if len(evidence) < 5:
                    evidence.append({"row": idx, "timestamp": str(row.get("Timestamp") or "")[:100],
                                     "value": value})
        status = "fail" if violations else "pass" if valid == count and count else "unknown"
        result.update(observed=extreme, valid_samples=valid, violations=violations,
                      evidence=evidence, status=status,
                      reason="limit_exceeded" if violations else "within_limit" if status == "pass"
                      else "partial_data" if valid else "no_data")
        results.append(result)
    overall = ("fail" if any(r["status"] == "fail" for r in results) else
               "pass" if results and all(r["status"] == "pass" for r in results) else "unknown")
    return {"overall": overall, "sample_count": count, "checks": results,
            "scope": "recorded_samples_only"}


# Local knowledge lookup: small, multilingual intent phrases and conservative
# token overlap, inspired by the support-widget's offline FAQ matching.
# An unknown request never triggers a tool or invents a response.
INTENTS = {
    "requirements": {
        "en": ["define mission", "mission requirements", "set requirements", "mission objective"],
        "he": ["הגדרת משימה", "הגדר משימה", "דרישות משימה", "מטרת משימה"],
        "ar": ["تعريف المهمة", "تحديد المهمة", "متطلبات المهمة", "هدف المهمة"],
    },
    "planning": {
        "en": ["plan route", "flight planning", "plan mission", "draw area"],
        "he": ["תכנון מסלול", "תכנן מסלול", "תכנון טיסה", "שרטוט אזור"],
        "ar": ["تخطيط المسار", "خطط المسار", "تخطيط الرحلة", "رسم المنطقة"],
    },
    "comparison": {
        "en": ["compare logs", "check discrepancies", "analyze telemetry", "mission gaps"],
        "he": ["השוואת לוגים", "השווה לוגים", "בדיקת פערים", "ניתוח לוג"],
        "ar": ["مقارنة السجلات", "قارن السجلات", "فحص الفجوات", "تحليل السجل"],
    },
    "limits": {
        "en": ["missing data", "altitude reference", "what is unknown", "limitations"],
        "he": ["נתונים חסרים", "ייחוס גובה", "מה לא ידוע", "מגבלות"],
        "ar": ["بيانات ناقصة", "مرجع الارتفاع", "قيود النظام", "بيانات مفقودة"],
    },
}
Language = Literal["en", "he", "ar"]


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold(), re.UNICODE))


def match_intent(message: str, language: Language) -> str:
    query = tokens(message)
    if not query:
        return "unknown"
    best = ("unknown", 0.0)
    for intent, translations in INTENTS.items():
        for phrase in translations[language]:
            target = tokens(phrase)
            common = len(query & target)
            score = 2 * common / (len(query) + len(target))
            if target <= query and len(target) >= 2:
                score = max(score, 0.8)
            if score > best[1]:
                best = (intent, score)
    return best[0] if best[1] >= 0.72 else "unknown"
