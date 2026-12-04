from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

from .models import CV, Profile

PORTALS = [
    ("LinkedIn", "https://www.linkedin.com/jobs/search/?keywords={q}&location={loc}"),
    ("Indeed", "https://mx.indeed.com/jobs?q={q}&l={loc}"),
    ("OCC", "https://www.occ.com.mx/empleos/de-{slug}/"),
    ("Computrabajo", "https://mx.computrabajo.com/trabajo-de-{slug}"),
]

MODALITY_LABEL = {
    "presencial": "Presencial",
    "hibrido": "Híbrido",
    "remoto": "Remoto",
    "cualquiera": "Cualquiera",
}


def _slug(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[áàäâ]", "a", value)
    value = re.sub(r"[éèëê]", "e", value)
    value = re.sub(r"[íìïî]", "i", value)
    value = re.sub(r"[óòöô]", "o", value)
    value = re.sub(r"[úùüû]", "u", value)
    value = re.sub(r"ñ", "n", value)
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def _links(title: str, location: str) -> list[dict[str, str]]:
    query = quote_plus(title)
    loc = quote_plus(location or "Guadalajara")
    slug = _slug(title)
    return [
        {
            "portal": name,
            "url": template.format(q=query, loc=loc, slug=slug),
        }
        for name, template in PORTALS
    ]


def _role_ideas(profile: Profile) -> list[dict[str, Any]]:
    skills = [str(skill) for skill in profile.skills if str(skill).strip()]
    tools = [str(tool) for tool in profile.tools if str(tool).strip()]
    roles = [str(role) for role in profile.desired_roles if str(role).strip()]

    if not roles:
        roles = ["Diseñador gráfico"]
        lowered = " ".join(skills + tools).lower()
        if any(word in lowered for word in ("brand", "marca", "identidad")):
            roles.append("Diseñador de identidad visual")
        if any(word in lowered for word in ("social", "instagram", "contenido")):
            roles.append("Diseñador de contenido para redes")
        if any(word in lowered for word in ("editorial", "maquet", "revista")):
            roles.append("Diseñador editorial")
        if any(word in lowered for word in ("ui", "figma", "web", "producto")):
            roles.append("Diseñador UI junior")
        if any(word in lowered for word in ("motion", "after", "animaci")):
            roles.append("Diseñador motion junior")

    ideas: list[dict[str, Any]] = []
    for role in roles[:5]:
        matched = [skill for skill in skills if skill.lower() in role.lower()]
        why = (
            "Coincide con las habilidades que registraste: "
            + ", ".join(matched[:3])
            if matched
            else "Es una búsqueda natural para tu perfil y tu portafolio actual."
        )
        ideas.append(
            {
                "title": role,
                "why": why,
                "keywords": (skills[:4] or [role]),
            }
        )
    return ideas


def _queries(profile: Profile, ideas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    location = profile.desired_location or profile.location or "Guadalajara"
    modality = MODALITY_LABEL.get(profile.desired_modality, "Híbrido")
    queries: list[dict[str, Any]] = []
    for idea in ideas[:4]:
        title = idea["title"]
        keywords = ", ".join([title, *idea.get("keywords", [])[:2]])
        queries.append(
            {
                "title": title,
                "keywords": keywords,
                "location": location,
                "modality": modality,
                "links": _links(title, location),
            }
        )
    return queries


def _profile_score(profile: Profile, cv: CV | None) -> int:
    score = 20
    checks = [
        (profile.headline, 8),
        (profile.location, 5),
        (profile.bio, 10),
        (profile.portfolio_url, 12),
        (profile.linkedin_url, 8),
        (len(profile.skills) >= 3, 12),
        (len(profile.tools) >= 2, 6),
        (len(profile.desired_roles) >= 1, 7),
        (profile.years_experience > 0, 6),
        (bool(cv), 6),
    ]
    for value, points in checks:
        if value:
            score += points
    return min(score, 100)


def _gaps(profile: Profile, cv: CV | None) -> list[str]:
    gaps: list[str] = []
    if not profile.portfolio_url:
        gaps.append("Agrega tu portafolio: es lo primero que revisa un reclutador.")
    if len(profile.skills) < 3:
        gaps.append("Suma al menos tres habilidades concretas (marca, editorial, social, UI…).")
    if not profile.linkedin_url:
        gaps.append("Completa tu LinkedIn para que las búsquedas te encuentren.")
    if not cv:
        gaps.append("Sube tu CV en PDF para personalizar mejor las recomendaciones.")
    elif not cv.text.strip():
        gaps.append("Tu CV no tiene texto legible; exporta una versión en PDF con texto.")
    if profile.years_experience == 0:
        gaps.append("Incluye prácticas, freelance o proyectos escolares como experiencia.")
    return gaps[:4]


def _tips(profile: Profile) -> list[str]:
    tips = [
        "Adapta el título de tu CV al puesto: mismas palabras que la vacante.",
        "Muestra 3 proyectos con problema, proceso y resultado; no solo la imagen final.",
        "Guarda una versión en PDF de una página y otra con detalle de casos.",
    ]
    if profile.desired_modality == "remoto":
        tips.append("Para remoto, indica tu zona horaria y enlaces a proyectos publicados.")
    if profile.salary_min:
        tips.append(
            "Investiga rangos antes de negociar y pide el presupuesto del proyecto por escrito."
        )
    return tips


def _summary(profile: Profile) -> str:
    role = ", ".join(profile.desired_roles[:2]) or "diseño gráfico"
    location = profile.desired_location or profile.location or "Guadalajara"
    modality = MODALITY_LABEL.get(profile.desired_modality, "Híbrido").lower()
    return (
        f"Perfil orientado a {role} en {location}, con preferencia {modality}. "
        "Las búsquedas de abajo comparan tu perfil con portales de empleo; "
        "revisa cada vacante y ajusta palabras clave antes de aplicar."
    )


def rule_based(profile: Profile, cv: CV | None) -> dict[str, Any]:
    ideas = _role_ideas(profile)
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "source": "rules",
        "summary": _summary(profile),
        "profileScore": _profile_score(profile, cv),
        "strengths": [
            item
            for item in [
                f"{len(profile.skills)} habilidades registradas" if profile.skills else "",
                "CV cargado" if cv else "",
                "Portafolio en línea" if profile.portfolio_url else "",
                f"{profile.years_experience} año(s) de experiencia"
                if profile.years_experience
                else "",
            ]
            if item
        ],
        "gaps": _gaps(profile, cv),
        "roleIdeas": ideas,
        "queries": _queries(profile, ideas),
        "tips": _tips(profile),
    }


def _ai_config() -> tuple[str, str, str] | None:
    api_key = os.environ.get("JOBS_AI_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    base = os.environ.get("JOBS_AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("JOBS_AI_MODEL", "gpt-4o-mini")
    return api_key, base, model


def _ai_prompt(profile: Profile, cv: CV | None) -> str:
    cv_text = (cv.text if cv else "").strip()[:6000]
    data = {
        "nombre": profile.display_name,
        "titular": profile.headline,
        "ubicacion": profile.location,
        "bio": profile.bio,
        "habilidades": profile.skills,
        "herramientas": profile.tools,
        "portafolio": profile.portfolio_url,
        "linkedin": profile.linkedin_url,
        "aniosExperiencia": profile.years_experience,
        "rolesDeseados": profile.desired_roles,
        "modalidadDeseada": profile.desired_modality,
        "ubicacionDeseada": profile.desired_location,
        "sueldoMinimo": profile.salary_min,
        "cv": cv_text,
    }
    return (
        "Eres un orientador laboral para diseñadores gráficos en México. "
        "Analiza el perfil y devuelve SOLO un objeto JSON válido, sin markdown, "
        "con esta forma exacta:\n"
        '{"summary": string, "profileScore": number (0-100), '
        '"strengths": string[3-4], "gaps": string[3-4], '
        '"roleIdeas": [{"title": string, "why": string, "keywords": string[]}], '
        '"queries": [{"title": string, "keywords": string, "location": string, '
        '"modality": string}], "tips": string[3-5]}\n'
        "Sé concreto, profesional y realista. No inventes empresas ni vacantes: "
        "propón puestos y palabras clave para buscar. Responde en español de México.\n"
        f"Perfil: {json.dumps(data, ensure_ascii=False)}"
    )


def _call_ai(profile: Profile, cv: CV | None) -> dict[str, Any] | None:
    config = _ai_config()
    if not config:
        return None
    api_key, base, model = config
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.4,
            "max_tokens": 1200,
            "messages": [
                {
                    "role": "system",
                    "content": "Respondes únicamente con JSON válido.",
                },
                {"role": "user", "content": _ai_prompt(profile, cv)},
            ],
            "response_format": {"type": "json_object"},
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        text = str(content).strip()
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            return None
        return parsed
    except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
        return None


def _merge_ai(base: dict[str, Any], ai: dict[str, Any]) -> dict[str, Any]:
    def strings(value: Any, limit: int) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip()[:220] for item in value if str(item).strip()][:limit]

    ideas: list[dict[str, Any]] = []
    if isinstance(ai.get("roleIdeas"), list):
        for idea in ai["roleIdeas"][:5]:
            if not isinstance(idea, dict) or not idea.get("title"):
                continue
            ideas.append(
                {
                    "title": str(idea["title"])[:90],
                    "why": str(idea.get("why", ""))[:260],
                    "keywords": strings(idea.get("keywords"), 6),
                }
            )

    queries: list[dict[str, Any]] = []
    if isinstance(ai.get("queries"), list):
        for query in ai["queries"][:5]:
            if not isinstance(query, dict) or not query.get("title"):
                continue
            title = str(query["title"])[:90]
            location = str(
                query.get("location") or base_location(base)
            )[:100]
            queries.append(
                {
                    "title": title,
                    "keywords": str(query.get("keywords") or title)[:160],
                    "location": location,
                    "modality": str(query.get("modality") or "Cualquiera")[:40],
                    "links": _links(title, location),
                }
            )

    merged = dict(base)
    merged["source"] = "ai"
    merged["summary"] = str(ai.get("summary") or base["summary"])[:600]
    try:
        score = int(ai.get("profileScore"))
        merged["profileScore"] = max(0, min(100, score))
    except (TypeError, ValueError):
        pass
    strengths = strings(ai.get("strengths"), 5)
    gaps = strings(ai.get("gaps"), 5)
    tips = strings(ai.get("tips"), 6)
    if strengths:
        merged["strengths"] = strengths
    if gaps:
        merged["gaps"] = gaps
    if tips:
        merged["tips"] = tips
    if ideas:
        merged["roleIdeas"] = ideas
    if queries:
        merged["queries"] = queries
    elif ideas:
        merged["queries"] = _queries_from_ideas(ideas, base)
    return merged


def base_location(base: dict[str, Any]) -> str:
    queries = base.get("queries") or []
    if queries:
        return str(queries[0].get("location") or "Guadalajara")
    return "Guadalajara"


def _queries_from_ideas(
    ideas: list[dict[str, Any]], base: dict[str, Any]
) -> list[dict[str, Any]]:
    location = base_location(base)
    return [
        {
            "title": idea["title"],
            "keywords": ", ".join([idea["title"], *idea.get("keywords", [])[:2]]),
            "location": location,
            "modality": "Cualquiera",
            "links": _links(idea["title"], location),
        }
        for idea in ideas[:4]
    ]


def recommend(profile: Profile, cv: CV | None) -> dict[str, Any]:
    base = rule_based(profile, cv)
    ai = _call_ai(profile, cv)
    if not ai:
        return base
    return _merge_ai(base, ai)
