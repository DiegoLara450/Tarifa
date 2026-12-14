from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone

from .models import CV, OperatingCost, Profile


def string_list(value: Any, *, limit: int = 20, max_length: int = 60) -> list[str]:
    """Acepta listas o texto separado por comas y devuelve una lista limpia."""

    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,;\n]", value)
    elif isinstance(value, (list, tuple)):
        parts = [str(item) for item in value]
    else:
        raise ValueError("Este campo debe ser una lista o texto separado por comas.")

    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        item = part.strip()[:max_length]
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def clean_url(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = f"https://{text}"
    validator = URLValidator(schemes=["http", "https"])
    try:
        validator(text)
    except ValidationError as exc:
        raise ValueError(f"{field} no parece una URL válida.") from exc
    return text[:200]


def cost_payload(profile: Profile) -> dict[str, Any]:
    cost = getattr(profile, "operating_cost", None)
    if cost is None:
        return {
            "software": 0,
            "equipment": 0,
            "internet": 0,
            "workspace": 0,
            "other": 0,
            "monthlyTotal": 0,
            "shareAnonymously": False,
            "updatedAt": None,
        }
    return {
        "software": cost.software,
        "equipment": cost.equipment,
        "internet": cost.internet,
        "workspace": cost.workspace,
        "other": cost.other,
        "monthlyTotal": cost.monthly_total,
        "shareAnonymously": cost.share_anonymously,
        "updatedAt": cost.updated_at.isoformat() if cost.updated_at else None,
    }


def _plan_active(profile: Profile) -> bool:
    plan = getattr(profile, "plan", "free") or "free"
    if plan == "pass":
        until = getattr(profile, "plan_active_until", None)
        if until is None:
            return True
        from django.utils import timezone

        return until >= timezone.now()
    if plan == "pro":
        until = getattr(profile, "plan_active_until", None)
        if until is None:
            return bool(getattr(profile, "mp_subscriber", False))
        from django.utils import timezone
        return until >= timezone.now()
    return bool(getattr(profile, "mp_subscriber", False))


def profile_payload(profile: Profile) -> dict[str, Any]:
    cv = getattr(profile, "cv", None)
    plan = getattr(profile, "plan", "free") or "free"
    if plan == "free" and getattr(profile, "mp_subscriber", False):
        plan = "pro"
    return {
        "displayName": profile.display_name,
        "career": profile.career,
        "headline": profile.headline,
        "location": profile.location,
        "bio": profile.bio,
        "skills": profile.skills,
        "tools": profile.tools,
        "portfolioUrl": profile.portfolio_url,
        "linkedinUrl": profile.linkedin_url,
        "yearsExperience": profile.years_experience,
        "availability": profile.availability,
        "desiredRoles": profile.desired_roles,
        "desiredModality": profile.desired_modality,
        "desiredLocation": profile.desired_location,
        "salaryMin": profile.salary_min,
        "researchConsent": profile.research_consent,
        "researchConsentAt": (
            profile.research_consent_at.isoformat()
            if profile.research_consent_at
            else None
        ),
        "researchConsentVersion": profile.research_consent_version,
        "operatingCost": cost_payload(profile),
        "updatedAt": profile.updated_at.isoformat() if profile.updated_at else None,
        "cv": cv_payload(cv) if cv else None,
        "payoutClabe": profile.payout_clabe,
        "payoutBankName": profile.payout_bank_name,
        "payoutHolderName": profile.payout_holder_name,
        "mpUserId": profile.mp_user_id,
        "mpConnected": bool(profile.mp_access_token),
        "mpSubscriber": profile.mp_subscriber,
        "mpPreapprovalId": profile.mp_preapproval_id,
        "plan": plan,
        "planActive": _plan_active(profile),
        "planActiveUntil": (
            profile.plan_active_until.isoformat()
            if getattr(profile, "plan_active_until", None)
            else None
        ),
    }


def cv_payload(cv: CV) -> dict[str, Any]:
    return {
        "name": cv.original_name,
        "size": cv.size,
        "contentType": cv.content_type,
        "uploadedAt": cv.uploaded_at.isoformat() if cv.uploaded_at else None,
        "hasText": bool(cv.text.strip()),
        "textPreview": cv.text.strip()[:280],
    }


def user_payload(user: User, profile: Profile) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": profile.display_name or user.first_name or user.get_username(),
        "profile": profile_payload(profile),
    }


def apply_operating_cost(profile: Profile, data: Any) -> OperatingCost | None:
    """Guarda los costos fijos mensuales, siempre opcionales y privados."""

    if data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError("Los costos deben enviarse como un objeto.")

    values: dict[str, int] = {}
    for key in ("software", "equipment", "internet", "workspace", "other"):
        if key not in data:
            values[key] = 0
            continue
        raw = data.get(key)
        if raw in (None, ""):
            values[key] = 0
            continue
        if isinstance(raw, bool):
            raise ValueError("Los costos deben ser números.")
        try:
            amount = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Los costos deben ser números.") from exc
        if amount < 0 or amount > 1_000_000:
            raise ValueError("Cada costo debe estar entre 0 y 1,000,000 MXN.")
        values[key] = amount

    share = data.get("shareAnonymously", False)
    if not isinstance(share, bool):
        raise ValueError("La opción de compartir costos no es válida.")

    if not any(values.values()) and not share:
        OperatingCost.objects.filter(profile=profile).delete()
        return None

    record, _ = OperatingCost.objects.update_or_create(
        profile=profile,
        defaults={**values, "share_anonymously": share},
    )
    return record


def apply_profile(profile: Profile, data: dict[str, Any]) -> Profile:
    """Actualiza campos conocidos del perfil y valida rangos básicos."""

    text_fields = {
        "displayName": ("display_name", 120),
        "headline": ("headline", 160),
        "location": ("location", 120),
        "desiredLocation": ("desired_location", 120),
    }
    for key, (attr, max_length) in text_fields.items():
        if key in data:
            setattr(profile, attr, str(data[key] or "").strip()[:max_length])

    if "career" in data:
        allowed = {choice[0] for choice in Profile.CAREERS}
        value = str(data["career"] or "").strip()
        if value and value not in allowed:
            raise ValueError("La carrera no es válida.")
        profile.career = value

    if "bio" in data:
        profile.bio = str(data["bio"] or "").strip()[:1200]

    if "payoutClabe" in data:
        clabe = re.sub(r"\s+", "", str(data["payoutClabe"] or ""))
        if clabe and (not clabe.isdigit() or len(clabe) != 18):
            raise ValueError("La CLABE debe tener 18 dígitos.")
        profile.payout_clabe = clabe
    if "payoutBankName" in data:
        profile.payout_bank_name = str(data["payoutBankName"] or "").strip()[:80]
    if "payoutHolderName" in data:
        profile.payout_holder_name = str(data["payoutHolderName"] or "").strip()[:120]

    for key, attr, limit in (
        ("skills", "skills", 24),
        ("tools", "tools", 16),
        ("desiredRoles", "desired_roles", 10),
    ):
        if key in data:
            setattr(profile, attr, string_list(data[key], limit=limit))

    if "portfolioUrl" in data:
        profile.portfolio_url = clean_url(data["portfolioUrl"], "El portafolio")
    if "linkedinUrl" in data:
        profile.linkedin_url = clean_url(data["linkedinUrl"], "LinkedIn")

    if "yearsExperience" in data:
        try:
            years = int(data["yearsExperience"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Los años de experiencia deben ser un número.") from exc
        if years < 0 or years > 60:
            raise ValueError("Los años de experiencia deben estar entre 0 y 60.")
        profile.years_experience = years

    if "salaryMin" in data:
        raw = data["salaryMin"]
        if raw in (None, "", 0, "0"):
            profile.salary_min = None
        else:
            try:
                salary = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError("El sueldo mínimo debe ser un número.") from exc
            if salary < 0 or salary > 1_000_000:
                raise ValueError("El sueldo mínimo no parece válido.")
            profile.salary_min = salary

    if "availability" in data:
        allowed = {choice[0] for choice in Profile.AVAILABILITY}
        value = str(data["availability"] or "")
        if value not in allowed:
            raise ValueError("La disponibilidad no es válida.")
        profile.availability = value

    if "desiredModality" in data:
        allowed = {choice[0] for choice in Profile.MODALITIES}
        value = str(data["desiredModality"] or "")
        if value not in allowed:
            raise ValueError("La modalidad no es válida.")
        profile.desired_modality = value

    if "researchConsent" in data:
        consent = data["researchConsent"]
        if not isinstance(consent, bool):
            raise ValueError("El consentimiento de investigación no es válido.")
        if consent != profile.research_consent:
            profile.research_consent = consent
            profile.research_consent_at = timezone.now()
            profile.research_consent_version = (
                settings.RESEARCH_CONSENT_VERSION if consent else ""
            )
        elif consent and not profile.research_consent_version:
            profile.research_consent_version = settings.RESEARCH_CONSENT_VERSION

    # Mercado Pago (campos administrados por backend/OAuth en flujo real)
    if "mpPreapprovalId" in data:
        profile.mp_preapproval_id = str(data["mpPreapprovalId"] or "").strip()[:100]
    if "mpUserId" in data:
        profile.mp_user_id = str(data["mpUserId"] or "").strip()[:60]

    profile.save()

    if "operatingCost" in data:
        apply_operating_cost(profile, data["operatingCost"])

    return profile


def ensure_profile(user: User) -> Profile:
    profile, _ = Profile.objects.get_or_create(
        user=user,
        defaults={
            "display_name": user.first_name or user.get_username(),
            "location": "Guadalajara, Jalisco",
            "desired_location": "Guadalajara, Jalisco",
            "desired_roles": ["Diseñador gráfico"],
        },
    )
    return profile
