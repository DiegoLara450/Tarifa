from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import ContactMessage


class Command(BaseCommand):
  """Borra mensajes de contacto que ya cumplieron su plazo de conservación."""

  help = "Elimina mensajes de contacto más antiguos que el plazo indicado."

  def add_arguments(self, parser) -> None:
    parser.add_argument(
      "--days",
      type=int,
      default=730,
      help="Días de conservación (por defecto 730, unos 24 meses).",
    )
    parser.add_argument(
      "--dry-run",
      action="store_true",
      help="Solo cuenta cuántos mensajes se borrarían.",
    )

  def handle(self, *args, **options) -> None:
    days = max(1, int(options["days"]))
    cutoff = timezone.now() - timedelta(days=days)
    queryset = ContactMessage.objects.filter(created_at__lt=cutoff)
    count = queryset.count()
    if options["dry_run"]:
      self.stdout.write(f"Se borrarían {count} mensajes anteriores a {cutoff:%Y-%m-%d}.")
      return
    queryset.delete()
    self.stdout.write(f"Borrados {count} mensajes anteriores a {cutoff:%Y-%m-%d}.")
