"""Resumen agregado de los perfiles que aceptaron participar en investigación.

Nunca devuelve nombres, correos, URLs ni filas individuales. Los promedios de
datos sensibles (sueldo y costos) se ocultan si hay menos de tres respuestas.
"""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

from django.utils import timezone

from .models import OperatingCost, Profile

MIN_COHORT = 3


def _top(counter: Counter[str], limit: int = 8) -> list[dict[str, Any]]:
    # No mostramos etiquetas únicas: un solo perfil no debe ser identificable.
    return [
        {"label": label, "count": count}
        for label, count in counter.most_common()
        if count >= MIN_COHORT
    ][:limit]


def _distribution(counter: Counter[str]) -> list[dict[str, Any]]:
    return [
        {"key": key, "count": count}
        for key, count in counter.most_common()
        if count >= MIN_COHORT
    ]


def _average(values: list[int]) -> int | None:
    if len(values) < MIN_COHORT:
        return None
    return round(sum(values) / len(values))


def _median(values: list[int]) -> int | None:
    if len(values) < MIN_COHORT:
        return None
    return round(statistics.median(values))


def summarize_research() -> dict[str, Any]:
    total_profiles = Profile.objects.count()
    profiles = Profile.objects.filter(research_consent=True)
    consenting = profiles.count()

    skills: Counter[str] = Counter()
    tools: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    modalities: Counter[str] = Counter()
    availability: Counter[str] = Counter()
    years: Counter[str] = Counter()
    salaries: list[int] = []

    for profile in profiles.only(
        "skills",
        "tools",
        "desired_roles",
        "desired_modality",
        "availability",
        "years_experience",
        "salary_min",
    ):
        skills.update(
            str(item).strip().lower()
            for item in profile.skills
            if str(item).strip()
        )
        tools.update(
            str(item).strip().lower()
            for item in profile.tools
            if str(item).strip()
        )
        roles.update(
            str(item).strip().lower()
            for item in profile.desired_roles
            if str(item).strip()
        )
        modalities[profile.desired_modality] += 1
        availability[profile.availability] += 1
        if profile.years_experience <= 0:
            years["sin_experiencia"] += 1
        elif profile.years_experience <= 2:
            years["1_2"] += 1
        elif profile.years_experience <= 5:
            years["3_5"] += 1
        else:
            years["6_mas"] += 1
        if profile.salary_min:
            salaries.append(profile.salary_min)

    cv_total = profiles.filter(cv__isnull=False).count()
    cv_with_text = profiles.filter(cv__text__gt="").count()

    costs = OperatingCost.objects.filter(share_anonymously=True)
    cost_rows = list(
        costs.values(
            "software",
            "equipment",
            "internet",
            "workspace",
            "other",
        )
    )
    totals = [
        row["software"]
        + row["equipment"]
        + row["internet"]
        + row["workspace"]
        + row["other"]
        for row in cost_rows
    ]
    cost_count = len(cost_rows)
    has_costs = cost_count >= MIN_COHORT

    return {
        "generatedAt": timezone.now().isoformat(),
        "profilesTotal": total_profiles,
        "consentingProfiles": consenting,
        "consentRate": (
            round((consenting / total_profiles) * 100) if total_profiles else 0
        ),
        "cvCount": cv_total,
        "cvWithTextCount": cv_with_text,
        "avgYearsExperience": (
            round(
                sum(
                    profiles.values_list("years_experience", flat=True)
                )
                / consenting,
                1,
            )
            if consenting >= MIN_COHORT
            else None
        ),
        "yearsDistribution": _distribution(years),
        "topSkills": _top(skills),
        "topTools": _top(tools),
        "topRoles": _top(roles),
        "modalities": _distribution(modalities),
        "availability": _distribution(availability),
        "salary": {
            "count": len(salaries),
            "avg": _average(salaries),
            "median": _median(salaries),
            "min": min(salaries) if len(salaries) >= MIN_COHORT else None,
            "max": max(salaries) if len(salaries) >= MIN_COHORT else None,
        },
        "operatingCosts": {
            "count": cost_count,
            "hasEnoughData": has_costs,
            "minCohort": MIN_COHORT,
            "avgSoftware": (
                _average([row["software"] for row in cost_rows]) if has_costs else None
            ),
            "avgEquipment": (
                _average([row["equipment"] for row in cost_rows])
                if has_costs
                else None
            ),
            "avgInternet": (
                _average([row["internet"] for row in cost_rows])
                if has_costs
                else None
            ),
            "avgWorkspace": (
                _average([row["workspace"] for row in cost_rows])
                if has_costs
                else None
            ),
            "avgOther": (
                _average([row["other"] for row in cost_rows]) if has_costs else None
            ),
            "avgMonthlyTotal": _average(totals),
            "medianMonthlyTotal": _median(totals),
            "minMonthlyTotal": min(totals) if has_costs else None,
            "maxMonthlyTotal": max(totals) if has_costs else None,
        },
    }
