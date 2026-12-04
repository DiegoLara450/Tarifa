"""Analítica anónima de cotizaciones.

No se guarda ningún identificador personal: ni correo, ni IP, ni token. El
objetivo es entender qué proyectos se cotizan más, en qué rangos de precio y con
qué combinación de extras. Los recálculos automáticos no se registran.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections import Counter
from datetime import timedelta
from typing import Any

from django.db.models import Avg, Count, Max, Min, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import QuoteEvent
from .pricing import CLIENTS, EXPERIENCE, EXTRAS, PROJECTS, RIGHTS, URGENCY

DEDUPE_WINDOW = timedelta(minutes=10)


def _label(table: dict[str, dict[str, Any]], key: str) -> str:
    value = table.get(key)
    return str(value["label"]) if value else key


def _percent(part: int, total: int) -> int:
    return round((part / total) * 100) if total else 0


def _round(value: float | None, digits: int = 0) -> float | int | None:
    if value is None:
        return None
    return round(value, digits)


def _percentile(values: list[int], percentile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * percentile)))
    return ordered[index]


def fingerprint(payload: dict[str, Any]) -> str:
    clean = {
        key: value
        for key, value in payload.items()
        if key != "record"
    }
    raw = json.dumps(clean, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_quote(payload: dict[str, Any], result: dict[str, Any]) -> QuoteEvent | None:
    """Guarda una cotización anónima, evitando duplicados inmediatos."""

    mark = fingerprint(payload)
    if QuoteEvent.objects.filter(
        fingerprint=mark, created_at__gte=timezone.now() - DEDUPE_WINDOW
    ).exists():
        return None

    options = result.get("options") or {}
    recommended = options.get("recomendada") or {}
    low = options.get("baja") or {}
    high = options.get("alta") or {}
    hours = result.get("hours") or {}

    event = QuoteEvent.objects.create(
        fingerprint=mark,
        project_type=str(payload.get("projectType") or ""),
        experience=str(payload.get("experience") or ""),
        complexity=str(payload.get("complexity") or ""),
        urgency=str(payload.get("urgency") or ""),
        rights=str(payload.get("rights") or ""),
        client_type=str(payload.get("client") or ""),
        extra_rounds=int(payload.get("extraRounds") or 0),
        extras=list(payload.get("extras") or []),
        invoice=bool(payload.get("invoice")),
        minimum_applied=bool(result.get("minimumApplied")),
        hours_project=int(hours.get("project") or 0),
        hours_extras=int(hours.get("extras") or 0),
        hours_total=int(hours.get("total") or 0),
        hourly_rate=int(result.get("hourlyRate") or 0),
        base=int(result.get("base") or 0),
        subtotal=int(result.get("subtotal") or 0),
        iva=int(result.get("iva") or 0),
        total=int(result.get("total") or 0),
        low_total=int(low.get("total") or 0),
        high_total=int(high.get("total") or 0),
        deposit=int(recommended.get("deposit") or result.get("deposit") or 0),
        effective_hourly=int(result.get("effectiveHourly") or 0),
        currency=str(result.get("currency") or "MXN"),
    )
    return event


def summarize_quotes(days: int = 90) -> dict[str, Any]:
    days = max(1, min(int(days or 90), 3650))
    since = timezone.now() - timedelta(days=days)
    qs = QuoteEvent.objects.filter(created_at__gte=since)

    total = qs.count()
    totals = list(qs.values_list("total", flat=True))
    hours = [value for value in qs.values_list("hours_total", flat=True) if value]
    avg_total = _round(qs.aggregate(value=Avg("total"))["value"])
    avg_hours = _round(qs.aggregate(value=Avg("hours_total"))["value"], 1)
    avg_hourly = _round(qs.aggregate(value=Avg("effective_hourly"))["value"])
    total_value = qs.aggregate(value=Sum("total"))["value"] or 0
    invoice_count = qs.filter(invoice=True).count()
    minimum_count = qs.filter(minimum_applied=True).count()

    top_projects = [
        {
            "key": row["project_type"],
            "label": _label(PROJECTS, row["project_type"]),
            "count": row["count"],
            "share": _percent(row["count"], total),
            "avgTotal": _round(row["avg_total"]),
            "avgHours": _round(row["avg_hours"], 1),
        }
        for row in qs.values("project_type")
        .annotate(
            count=Count("id"),
            avg_total=Avg("total"),
            avg_hours=Avg("hours_total"),
        )
        .order_by("-count", "-avg_total")[:8]
    ]

    extra_counter: Counter[str] = Counter()
    for items in qs.values_list("extras", flat=True):
        if isinstance(items, list):
            extra_counter.update(str(item) for item in items if item)
    top_extras = [
        {
            "key": key,
            "label": _label(EXTRAS, key),
            "count": count,
            "share": _percent(count, total),
        }
        for key, count in extra_counter.most_common(8)
    ]

    by_experience = [
        {
            "key": row["experience"],
            "label": _label(EXPERIENCE, row["experience"]),
            "count": row["count"],
            "share": _percent(row["count"], total),
            "avgTotal": _round(row["avg_total"]),
            "avgHours": _round(row["avg_hours"], 1),
        }
        for row in qs.values("experience")
        .annotate(
            count=Count("id"),
            avg_total=Avg("total"),
            avg_hours=Avg("hours_total"),
        )
        .order_by("-count")
    ]

    by_client = [
        {
            "key": row["client_type"],
            "label": _label(CLIENTS, row["client_type"]),
            "count": row["count"],
            "share": _percent(row["count"], total),
            "avgTotal": _round(row["avg_total"]),
        }
        for row in qs.values("client_type")
        .annotate(count=Count("id"), avg_total=Avg("total"))
        .order_by("-count")
    ]

    by_urgency = [
        {
            "key": row["urgency"],
            "label": _label(URGENCY, row["urgency"]),
            "count": row["count"],
            "share": _percent(row["count"], total),
        }
        for row in qs.values("urgency")
        .annotate(count=Count("id"))
        .order_by("-count")
    ]

    by_rights = [
        {
            "key": row["rights"],
            "label": _label(RIGHTS, row["rights"]),
            "count": row["count"],
            "share": _percent(row["count"], total),
        }
        for row in qs.values("rights")
        .annotate(count=Count("id"))
        .order_by("-count")
    ]

    trend = [
        {
            "month": row["month"].strftime("%Y-%m") if row["month"] else "",
            "count": row["count"],
            "avgTotal": _round(row["avg_total"]),
        }
        for row in qs.annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(count=Count("id"), avg_total=Avg("total"))
        .order_by("month")
    ]

    return {
        "days": days,
        "since": since.isoformat(),
        "totalQuotes": total,
        "totalValue": total_value,
        "avgTotal": avg_total,
        "avgHours": avg_hours,
        "avgEffectiveHourly": avg_hourly,
        "medianTotal": _round(statistics.median(totals), 0) if totals else None,
        "p25Total": _percentile(totals, 0.25),
        "p75Total": _percentile(totals, 0.75),
        "minTotal": _round(qs.aggregate(value=Min("total"))["value"]),
        "maxTotal": _round(qs.aggregate(value=Max("total"))["value"]),
        "invoiceShare": _percent(invoice_count, total),
        "minimumShare": _percent(minimum_count, total),
        "topProjects": top_projects,
        "topExtras": top_extras,
        "byExperience": by_experience,
        "byClient": by_client,
        "byUrgency": by_urgency,
        "byRights": by_rights,
        "trend": trend,
        "topProject": top_projects[0] if top_projects else None,
        "topExtra": top_extras[0] if top_extras else None,
    }
