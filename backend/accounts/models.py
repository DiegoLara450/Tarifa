from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models


class Profile(models.Model):
    """Datos profesionales que la persona comparte para recibir recomendaciones."""

    CAREERS = [
        ("diseno-grafico", "Diseño gráfico"),
        ("arquitectura", "Arquitectura / interiorismo"),
        ("fotografia", "Fotografía / video"),
        ("programacion", "Programación / web"),
        ("mercadotecnia", "Mercadotecnia / contenido"),
        ("audiovisual", "Producción audiovisual"),
        ("musica", "Música y audio"),
        ("animacion-3d", "Animación y 3D"),
        ("diseno-industrial", "Diseño industrial"),
        ("escritura", "Escritura y edición"),
        ("artes-visuales", "Artes visuales"),
        ("artes-escenicas", "Artes escénicas"),
        ("otra", "Otra carrera creativa"),
    ]

    MODALITIES = [
        ("presencial", "Presencial"),
        ("hibrido", "Híbrido"),
        ("remoto", "Remoto"),
        ("cualquiera", "Cualquiera"),
    ]

    AVAILABILITY = [
        ("inmediata", "Inmediata"),
        ("1_mes", "En un mes"),
        ("3_meses", "En tres meses"),
        ("explorando", "Solo explorando"),
    ]

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="profile"
    )
    display_name = models.CharField(max_length=120, blank=True)
    career = models.CharField(max_length=40, choices=CAREERS, blank=True, default="")
    headline = models.CharField(max_length=160, blank=True)
    location = models.CharField(max_length=120, blank=True)
    bio = models.TextField(blank=True)
    skills = models.JSONField(default=list, blank=True)
    tools = models.JSONField(default=list, blank=True)
    portfolio_url = models.URLField(blank=True)
    linkedin_url = models.URLField(blank=True)
    years_experience = models.PositiveSmallIntegerField(default=0)
    availability = models.CharField(
        max_length=20, choices=AVAILABILITY, default="inmediata"
    )
    desired_roles = models.JSONField(default=list, blank=True)
    desired_modality = models.CharField(
        max_length=20, choices=MODALITIES, default="hibrido"
    )
    desired_location = models.CharField(max_length=120, blank=True)
    salary_min = models.PositiveIntegerField(null=True, blank=True)
    research_consent = models.BooleanField(default=False)
    research_consent_at = models.DateTimeField(null=True, blank=True)
    research_consent_version = models.CharField(max_length=20, blank=True)
    # Datos de cobro (para recibir pagos de clientes)
    payout_clabe = models.CharField(max_length=18, blank=True)
    payout_bank_name = models.CharField(max_length=80, blank=True)
    payout_holder_name = models.CharField(max_length=120, blank=True)
    # Mercado Pago
    mp_user_id = models.CharField(max_length=60, blank=True, db_index=True)
    mp_access_token = models.TextField(blank=True)
    mp_preapproval_id = models.CharField(max_length=100, blank=True, db_index=True)
    mp_subscriber = models.BooleanField(default=False)
    # Token del último checkout del Pase diario, para conciliar pagos si el
    # webhook tarda o no llega.
    mp_pass_token = models.CharField(max_length=32, blank=True)
    # Planes de uso
    PLAN_FREE = "free"
    PLAN_PASS = "pass"      # pase diario $25 MXN (24 horas)
    PLAN_PRO = "pro"        # mensual $69 MXN
    PLAN_CHOICES = [
        (PLAN_FREE, "Gratis"),
        (PLAN_PASS, "Pase diario"),
        (PLAN_PRO, "Pro mensual"),
    ]
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES, default=PLAN_FREE)
    plan_active_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Perfil de {self.user.get_username()}"


class OperatingCost(models.Model):
    """Costos fijos mensuales declarados por la persona.

    Son datos financieros personales: solo se agregan en las estadísticas si
    ``share_anonymously`` está activo. El panel nunca muestra filas individuales.
    """

    profile = models.OneToOneField(
        Profile, on_delete=models.CASCADE, related_name="operating_cost"
    )
    software = models.PositiveIntegerField(default=0)
    equipment = models.PositiveIntegerField(default=0)
    internet = models.PositiveIntegerField(default=0)
    workspace = models.PositiveIntegerField(default=0)
    other = models.PositiveIntegerField(default=0)
    share_anonymously = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def monthly_total(self) -> int:
        return (
            self.software
            + self.equipment
            + self.internet
            + self.workspace
            + self.other
        )

    def __str__(self) -> str:
        return f"Costos de {self.profile.user.get_username()}"


class AuthToken(models.Model):
    """Token simple para usar la API desde el sitio estático (sin cookies)."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="auth_token"
    )
    key = models.CharField(max_length=64, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Token de {self.user.get_username()}"


class ContactMessage(models.Model):
    """Mensaje del formulario público de contacto/soporte.

    Se guarda siempre en la base para no perderlo si el correo saliente no
    está configurado o falla. El aviso por correo es best-effort.
    """

    name = models.CharField(max_length=120, blank=True)
    email = models.EmailField()
    message = models.TextField()
    page = models.CharField(max_length=200, blank=True)
    handled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.email} · {self.created_at:%Y-%m-%d %H:%M}"


class CV(models.Model):
    profile = models.OneToOneField(
        Profile, on_delete=models.CASCADE, related_name="cv"
    )
    file = models.FileField(upload_to="cvs/%Y/%m/")
    # Copia del archivo dentro de la base de datos. El disco de Render es
    # efímero; así el CV sobrevive a reinicios y redeploys.
    data = models.BinaryField(default=b"", editable=False)
    original_name = models.CharField(max_length=255)
    size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=120, blank=True)
    text = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return self.original_name
