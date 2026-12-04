from __future__ import annotations

from django.conf import settings
from django.db import models


class QuoteEvent(models.Model):
    """Una cotización completada, sin datos personales.

    Se guarda solo cuando la persona pulsa «Calcular mi tarifa» y el backend
    recibe ``record: true``. Los recálculos automáticos no se registran para no
    inflar la demanda con cada cambio de campo.
    """

    fingerprint = models.CharField(max_length=64, db_index=True)
    project_type = models.CharField(max_length=40, db_index=True)
    experience = models.CharField(max_length=40, db_index=True)
    complexity = models.CharField(max_length=20)
    urgency = models.CharField(max_length=20)
    rights = models.CharField(max_length=20)
    client_type = models.CharField(max_length=20)
    extra_rounds = models.PositiveSmallIntegerField(default=0)
    extras = models.JSONField(default=list, blank=True)
    invoice = models.BooleanField(default=False)
    minimum_applied = models.BooleanField(default=False)
    hours_project = models.PositiveSmallIntegerField(default=0)
    hours_extras = models.PositiveSmallIntegerField(default=0)
    hours_total = models.PositiveSmallIntegerField(default=0)
    hourly_rate = models.PositiveIntegerField(default=0)
    base = models.PositiveIntegerField(default=0)
    subtotal = models.PositiveIntegerField(default=0)
    iva = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    low_total = models.PositiveIntegerField(default=0)
    high_total = models.PositiveIntegerField(default=0)
    deposit = models.PositiveIntegerField(default=0)
    effective_hourly = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="MXN")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project_type", "created_at"]),
            models.Index(fields=["experience", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.project_type} · ${self.total:,} MXN · {self.created_at:%Y-%m-%d}"


class SharedQuote(models.Model):
    """Cotización compartida públicamente mediante un token único."""

    token = models.CharField(max_length=32, unique=True, db_index=True)
    payload = models.JSONField()  # QuoteInput + result
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    view_count = models.PositiveIntegerField(default=0)
    last_viewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Cotización compartida {self.token[:8]} · {self.created_at:%Y-%m-%d}"


class SavedQuote(models.Model):
    """Cotización guardada por un usuario autenticado."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_quotes",
    )
    folio = models.PositiveIntegerField()
    name = models.CharField(max_length=120, blank=True)
    input = models.JSONField()  # QuoteInput
    result = models.JSONField()  # QuoteResult
    currency = models.CharField(max_length=3, default="MXN")
    tier = models.CharField(max_length=20, default="recomendada")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "folio"],
                name="unique_user_folio",
            ),
        ]

    def __str__(self) -> str:
        return f"Folio {self.folio} · {self.user.get_username()} · {self.created_at:%Y-%m-%d}"


class PaymentLink(models.Model):
    """Link de pago para una cotización (Mercado Pago)."""

    STATUS = [
        ("pending", "Pendiente"),
        ("paid", "Pagado"),
        ("cancelled", "Cancelado"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_links",
    )
    token = models.CharField(max_length=32, unique=True, db_index=True)
    concept = models.CharField(max_length=160, blank=True)
    amount_mxn = models.PositiveIntegerField()
    platform_fee_mxn = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="MXN")
    status = models.CharField(max_length=20, choices=STATUS, default="pending")
    mp_preference_id = models.CharField(max_length=120, blank=True)
    mp_payment_id = models.CharField(max_length=120, blank=True, db_index=True)
    init_point = models.URLField(blank=True)
    payout_clabe = models.CharField(max_length=18, blank=True)
    quote_payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Pago {self.token[:8]} · ${self.amount_mxn} MXN · {self.status}"