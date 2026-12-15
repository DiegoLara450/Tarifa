from __future__ import annotations

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
  """Vuelca todos los datos en JSON, omitiendo tablas que aún no existen.

  Sirve para tomar un respaldo antes de aplicar migraciones: si una tabla
  nueva todavía no está en la base, se excluye en lugar de romper el volcado.
  """

  help = "Respaldo lógico de la base en JSON (para migraciones y copias)."

  def handle(self, *args, **options) -> None:
    existing_tables = set(connection.introspection.table_names())
    excludes = ["contenttypes", "auth.permission"]
    for model in apps.get_models():
      if model._meta.db_table not in existing_tables:
        excludes.append(model._meta.label_lower)

    self.stderr.write(
      f"Tablas existentes: {len(existing_tables)} · modelos omitidos: "
      f"{len([item for item in excludes if '.' in item])}"
    )
    call_command(
      "dumpdata",
      "--natural-foreign",
      "--indent",
      "2",
      *[f"--exclude={item}" for item in excludes],
      stdout=self.stdout,
    )
