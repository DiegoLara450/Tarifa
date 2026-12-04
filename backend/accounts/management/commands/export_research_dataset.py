from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Profile

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+", re.IGNORECASE)
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
SPACE_RE = re.compile(r"[ \t]+")


def redact(text: str, profile: Profile) -> str:
  """Redacción básica de datos de contacto antes de exportar texto de CV."""

  # Primero correos, URLs y teléfonos: así un nombre dentro de un correo no
  # deja un fragmento del dominio ni impide reconocer el dato completo.
  cleaned = EMAIL_RE.sub("[CORREO]", text)
  cleaned = URL_RE.sub("[URL]", cleaned)
  cleaned = PHONE_RE.sub("[TELÉFONO]", cleaned)

  identifiers = [
    profile.display_name,
    profile.user.first_name,
    profile.user.last_name,
    profile.user.email,
    profile.user.username,
  ]
  for value in identifiers:
    value = (value or "").strip()
    if len(value) >= 3:
      cleaned = re.sub(
        rf"(?<!\w){re.escape(value)}(?!\w)",
        "[DATO]",
        cleaned,
        flags=re.IGNORECASE,
      )

  cleaned = SPACE_RE.sub(" ", cleaned)
  cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
  return cleaned.strip()[:12000]


class Command(BaseCommand):
  help = (
    "Exporta un dataset JSONL anonimizado de perfiles que aceptaron "
    "participar en investigación. No incluye nombre, correo ni enlaces."
  )

  def add_arguments(self, parser) -> None:
    parser.add_argument(
      "--output",
      default="research_dataset.jsonl",
      help="Ruta del archivo JSONL de salida.",
    )
    parser.add_argument(
      "--include-cv",
      action="store_true",
      help="Incluye texto de CV redactado (solo con consentimiento explícito).",
    )

  def handle(self, *args: Any, **options: Any) -> None:
    output = Path(options["output"]).expanduser()
    include_cv = bool(options["include_cv"])

    profiles = (
      Profile.objects.filter(research_consent=True)
      .select_related("user", "cv", "operating_cost")
      .order_by("pk")
    )

    count = 0
    with_cv = 0
    with_costs = 0

    if output.parent and not output.parent.exists():
      raise CommandError(f"No existe la carpeta: {output.parent}")

    with output.open("w", encoding="utf-8") as handle:
      for profile in profiles.iterator():
        cv = getattr(profile, "cv", None)
        cost = getattr(profile, "operating_cost", None)
        row: dict[str, Any] = {
          "id": uuid.uuid4().hex,
          "source": "tarifa-tarifa",
          "consentVersion": profile.research_consent_version
          or settings.RESEARCH_CONSENT_VERSION,
          "yearsExperience": profile.years_experience,
          "skills": profile.skills,
          "tools": profile.tools,
          "desiredRoles": profile.desired_roles,
          "desiredModality": profile.desired_modality,
          "availability": profile.availability,
          "salaryMin": profile.salary_min,
          "hasCv": bool(cv),
          "cvHasText": bool(cv and cv.text.strip()),
        }

        if include_cv and cv and cv.text.strip():
          row["cvText"] = redact(cv.text, profile)
          with_cv += 1

        if cost and cost.share_anonymously:
          row["operatingCost"] = {
            "software": cost.software,
            "equipment": cost.equipment,
            "internet": cost.internet,
            "workspace": cost.workspace,
            "other": cost.other,
            "monthlyTotal": cost.monthly_total,
          }
          with_costs += 1

        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        count += 1

    self.stdout.write(
      self.style.SUCCESS(
        f"Exportados {count} perfiles con consentimiento en {output}."
      )
    )
    if include_cv:
      self.stdout.write(f"CV incluidos (texto redactado): {with_cv}.")
    self.stdout.write(f"Costos compartidos incluidos: {with_costs}.")
    self.stdout.write(
      "Revisa siempre el archivo antes de usarlo: la redacción es automática "
      "y no sustituye una revisión humana."
    )
