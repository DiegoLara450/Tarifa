from __future__ import annotations

import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import CV, ContactMessage, OperatingCost, Profile
from tarifa.email_backend import ResendEmailBackend


class AccountApiTests(TestCase):
  def setUp(self) -> None:
    self.media = tempfile.mkdtemp()
    self.override = override_settings(MEDIA_ROOT=self.media)
    self.override.enable()

  def tearDown(self) -> None:
    self.override.disable()
    shutil.rmtree(self.media, ignore_errors=True)

  def post_json(self, path: str, payload: dict, token: str | None = None):
    headers = {}
    if token:
      headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return self.client.post(
      path,
      data=json.dumps(payload),
      content_type="application/json",
      **headers,
    )

  def register(self, email: str = "diseno@tarifa.mx"):
    response = self.post_json(
      "/api/auth/register",
      {"name": "Ana Diseño", "email": email, "password": "secreto123"},
    )
    self.assertEqual(response.status_code, 201, response.content)
    return response.json()

  def test_register_login_and_session(self) -> None:
    data = self.register()
    self.assertTrue(data["token"])
    self.assertEqual(data["user"]["email"], "diseno@tarifa.mx")

    session = self.client.get(
      "/api/auth/session",
      HTTP_AUTHORIZATION=f"Bearer {data['token']}",
    )
    self.assertEqual(session.status_code, 200)
    self.assertTrue(session.json()["authenticated"])

    login = self.post_json(
      "/api/auth/login",
      {"email": "diseno@tarifa.mx", "password": "secreto123"},
    )
    self.assertEqual(login.status_code, 200)
    self.assertTrue(login.json()["token"])

  def test_register_rejects_duplicates_and_bad_passwords(self) -> None:
    self.register()
    duplicate = self.post_json(
      "/api/auth/register",
      {"email": "diseno@tarifa.mx", "password": "secreto123"},
    )
    self.assertEqual(duplicate.status_code, 409)

    short = self.post_json(
      "/api/auth/register",
      {"email": "otra@tarifa.mx", "password": "123"},
    )
    self.assertEqual(short.status_code, 400)
    self.assertIn("password", short.json()["fields"])

  def test_profile_requires_token_and_updates(self) -> None:
    unauthorized = self.client.get("/api/profile")
    self.assertEqual(unauthorized.status_code, 401)

    token = self.register()["token"]
    update = self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "headline": "Diseñadora de marcas",
          "skills": "branding, editorial, Figma",
          "portfolioUrl": "mi-portafolio.com",
          "desiredRoles": ["Diseñadora de marca"],
          "desiredModality": "remoto",
          "yearsExperience": 2,
          "salaryMin": 18000,
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(update.status_code, 200, update.content)
    profile = update.json()["profile"]
    self.assertEqual(profile["skills"], ["branding", "editorial", "Figma"])
    self.assertEqual(profile["portfolioUrl"], "https://mi-portafolio.com")
    self.assertEqual(profile["desiredModality"], "remoto")

  def test_cv_upload_and_delete(self) -> None:
    token = self.register()["token"]
    upload = SimpleUploadedFile(
      "cv.txt",
      "Ana Diseño\nBranding y diseño editorial\nFigma, Illustrator".encode(),
      content_type="text/plain",
    )
    response = self.client.post(
      "/api/profile/cv",
      {"file": upload},
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(response.status_code, 201, response.content)
    payload = response.json()["cv"]
    self.assertEqual(payload["name"], "cv.txt")
    self.assertTrue(payload["hasText"])
    self.assertEqual(CV.objects.count(), 1)

    content = "Ana Diseño\nBranding y diseño editorial\nFigma, Illustrator".encode()
    record = CV.objects.get()
    self.assertEqual(bytes(record.data), content)

    # Aunque el disco efímero pierda el archivo, la copia en la base sigue.
    record.file.delete(save=False)
    download = self.client.get(
      "/api/profile/cv/file",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(download.status_code, 200, download.content)
    self.assertEqual(download.content, content)
    self.assertIn("attachment", download["Content-Disposition"])

    deleted = self.client.delete(
      "/api/profile/cv",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(deleted.status_code, 200)
    self.assertIsNone(deleted.json()["cv"])
    self.assertEqual(CV.objects.count(), 0)

  @override_settings(EMAIL_DELIVERY_CONFIGURED=False)
  def test_password_reset_without_email_is_explicit(self) -> None:
    self.register()
    response = self.post_json(
      "/api/auth/password/reset", {"email": "diseno@tarifa.mx"}
    )
    self.assertEqual(response.status_code, 503)
    self.assertIn("no está habilitada", response.json()["error"])

  def test_recommendations_use_profile(self) -> None:
    token = self.register()["token"]
    self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "skills": ["branding", "editorial"],
          "desiredRoles": ["Diseñador de marca"],
          "desiredLocation": "Guadalajara",
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    response = self.client.get(
      "/api/jobs/recommendations",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(response.status_code, 200, response.content)
    data = response.json()
    self.assertEqual(data["source"], "rules")
    self.assertTrue(data["queries"])
    self.assertIn("links", data["queries"][0])
    self.assertTrue(
      any(
        link["portal"] == "LinkedIn"
        for link in data["queries"][0]["links"]
      )
    )

  def test_recommendations_require_auth(self) -> None:
    response = self.client.get("/api/jobs/recommendations")
    self.assertEqual(response.status_code, 401)

  def test_cv_rejects_unknown_extension(self) -> None:
    token = self.register()["token"]
    upload = SimpleUploadedFile(
      "virus.exe", b"MZ", content_type="application/octet-stream"
    )
    response = self.client.post(
      "/api/profile/cv",
      {"file": upload},
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(response.status_code, 400)
    self.assertEqual(CV.objects.count(), 0)

  def test_ai_merge_builds_safe_portal_links(self) -> None:
    from unittest.mock import patch

    from accounts.jobs import recommend
    from accounts.models import Profile

    token = self.register()["token"]
    profile = Profile.objects.get(user__email="diseno@tarifa.mx")
    ai_payload = {
      "summary": "Perfil con buen potencial para marca.",
      "profileScore": 82,
      "strengths": ["Portafolio claro", "Habilidades de marca"],
      "gaps": ["Falta LinkedIn"],
      "roleIdeas": [
        {
          "title": "Diseñador de marca junior",
          "why": "Encaja con tu portafolio.",
          "keywords": ["branding", "identidad"],
        }
      ],
      "queries": [
        {
          "title": "Diseñador de marca junior",
          "keywords": "branding, identidad",
          "location": "Guadalajara",
          "modality": "Híbrido",
        }
      ],
      "tips": ["Adapta tu CV a cada vacante."],
    }
    with patch("accounts.jobs._call_ai", return_value=ai_payload):
      result = recommend(profile, None)

    self.assertTrue(token)
    self.assertEqual(result["source"], "ai")
    self.assertEqual(result["profileScore"], 82)
    self.assertEqual(result["queries"][0]["title"], "Diseñador de marca junior")
    self.assertTrue(
      all(
        link["url"].startswith("https://")
        for link in result["queries"][0]["links"]
      )
    )

  def test_profile_research_consent_and_operating_costs(self) -> None:
    token = self.register()["token"]
    response = self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "researchConsent": True,
          "operatingCost": {
            "software": 500,
            "equipment": 250,
            "internet": 600,
            "workspace": 0,
            "other": 200,
            "shareAnonymously": True,
          },
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(response.status_code, 200, response.content)
    profile = response.json()["profile"]
    self.assertTrue(profile["researchConsent"])
    self.assertTrue(profile["researchConsentAt"])
    self.assertTrue(profile["researchConsentVersion"])
    self.assertEqual(profile["operatingCost"]["monthlyTotal"], 1550)
    self.assertTrue(profile["operatingCost"]["shareAnonymously"])
    self.assertEqual(OperatingCost.objects.count(), 1)

    revoked = self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "researchConsent": False,
          "operatingCost": {
            "software": 0,
            "equipment": 0,
            "internet": 0,
            "workspace": 0,
            "other": 0,
            "shareAnonymously": False,
          },
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(revoked.status_code, 200, revoked.content)
    profile = revoked.json()["profile"]
    self.assertFalse(profile["researchConsent"])
    self.assertEqual(profile["researchConsentVersion"], "")
    self.assertEqual(profile["operatingCost"]["monthlyTotal"], 0)
    self.assertEqual(OperatingCost.objects.count(), 0)

  @override_settings(INSIGHTS_TOKEN="test-insights-token")
  def test_insights_overview_requires_token_and_aggregates(self) -> None:
    token = self.register()["token"]
    self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "researchConsent": True,
          "skills": ["branding", "editorial"],
          "tools": ["Figma"],
          "operatingCost": {
            "software": 400,
            "internet": 500,
            "shareAnonymously": True,
          },
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.client.post(
      "/api/quote",
      data=json.dumps(
        {
          "projectType": "identidad",
          "experience": "intermedio",
          "complexity": "media",
          "urgency": "normal",
          "rights": "local",
          "client": "emprendimiento",
          "extraRounds": 0,
          "extras": ["manual"],
          "invoice": False,
          "record": True,
        }
      ),
      content_type="application/json",
    )

    self.assertEqual(self.client.get("/api/insights/overview").status_code, 401)
    bad = self.client.get(
      "/api/insights/overview",
      HTTP_AUTHORIZATION="Bearer nope",
    )
    self.assertEqual(bad.status_code, 401)

    response = self.client.get(
      "/api/insights/overview?days=30",
      HTTP_AUTHORIZATION="Bearer test-insights-token",
    )
    self.assertEqual(response.status_code, 200, response.content)
    data = response.json()
    self.assertEqual(data["quotes"]["totalQuotes"], 1)
    self.assertEqual(data["quotes"]["topProjects"][0]["key"], "identidad")
    self.assertEqual(data["research"]["consentingProfiles"], 1)
    self.assertEqual(data["research"]["operatingCosts"]["count"], 1)
    self.assertIsNone(data["research"]["operatingCosts"]["avgMonthlyTotal"])
    self.assertIsNone(data["research"]["avgYearsExperience"])
    self.assertEqual(data["research"]["topSkills"], [])
    self.assertEqual(data["research"]["topTools"], [])

  @override_settings(INSIGHTS_TOKEN="")
  def test_insights_requires_configuration(self) -> None:
    response = self.client.get("/api/insights/overview")
    self.assertEqual(response.status_code, 503)

  def test_research_export_redacts_personal_data(self) -> None:
    token = self.register()["token"]
    self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "displayName": "Ana Diseño",
          "researchConsent": True,
          "skills": ["branding", "editorial"],
          "tools": ["Figma"],
          "desiredRoles": ["Diseñadora editorial"],
          "operatingCost": {
            "software": 400,
            "internet": 500,
            "shareAnonymously": True,
          },
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    upload = SimpleUploadedFile(
      "cv.txt",
      (
        "Ana Diseño\n"
        "ana@example.com\n"
        "555 123 4567\n"
        "https://ana.example.com\n"
        "Branding y diseño editorial\n"
      ).encode(),
      content_type="text/plain",
    )
    self.client.post(
      "/api/profile/cv",
      {"file": upload},
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    output = Path(self.media) / "research.jsonl"
    call_command(
      "export_research_dataset",
      output=str(output),
      include_cv=True,
    )
    rows = [
      json.loads(line)
      for line in output.read_text(encoding="utf-8").splitlines()
      if line.strip()
    ]
    self.assertEqual(len(rows), 1)
    row = rows[0]
    self.assertEqual(row["skills"], ["branding", "editorial"])
    self.assertEqual(row["operatingCost"]["monthlyTotal"], 900)
    self.assertNotIn("Ana Diseño", json.dumps(row, ensure_ascii=False))
    self.assertNotIn("ana@example.com", row["cvText"])
    self.assertIn("[CORREO]", row["cvText"])
    self.assertNotIn("https://ana.example.com", row["cvText"])
    self.assertNotIn("555 123 4567", row["cvText"])

  def test_research_export_excludes_profiles_without_consent(self) -> None:
    token = self.register()["token"]
    self.client.put(
      "/api/profile",
      data=json.dumps(
        {
          "skills": ["branding"],
          "operatingCost": {
            "software": 400,
            "internet": 500,
            "shareAnonymously": False,
          },
        }
      ),
      content_type="application/json",
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    output = Path(self.media) / "research.jsonl"
    call_command(
      "export_research_dataset",
      output=str(output),
      include_cv=True,
    )
    rows = [
      json.loads(line)
      for line in output.read_text(encoding="utf-8").splitlines()
      if line.strip()
    ]
    self.assertEqual(rows, [])

  def test_delete_account_requires_password_and_removes_data(self) -> None:
    token = self.register(email="borrar@tarifa.mx")["token"]
    upload = SimpleUploadedFile(
      "cv.txt", b"Branding y diseno editorial", content_type="text/plain"
    )
    self.client.post(
      "/api/profile/cv",
      {"file": upload},
      HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    self.assertEqual(CV.objects.count(), 1)
    ContactMessage.objects.create(
      email="borrar@tarifa.mx",
      message="Quiero eliminar mi cuenta y todos mis datos.",
    )

    wrong = self.post_json(
      "/api/auth/account/delete",
      {"password": "incorrecta", "confirm": "ELIMINAR"},
      token,
    )
    self.assertEqual(wrong.status_code, 403)
    self.assertTrue(User.objects.filter(email="borrar@tarifa.mx").exists())

    ok = self.post_json(
      "/api/auth/account/delete",
      {"password": "secreto123", "confirm": "ELIMINAR"},
      token,
    )
    self.assertEqual(ok.status_code, 200, ok.content)
    self.assertFalse(User.objects.filter(email="borrar@tarifa.mx").exists())
    self.assertEqual(CV.objects.count(), 0)
    self.assertEqual(OperatingCost.objects.count(), 0)
    self.assertEqual(ContactMessage.objects.count(), 0)

  @override_settings(RATELIMIT_ENABLE=True)
  def test_contact_rate_limit_returns_429(self) -> None:
    cache.clear()
    try:
      statuses = [
        self.post_json(
          "/api/contact",
          {"email": "no-es-correo", "message": "corto"},
        ).status_code
        for _ in range(11)
      ]
    finally:
      cache.clear()

    self.assertEqual(statuses[:10], [400] * 10)
    self.assertEqual(statuses[10], 429)

  @override_settings(MP_ACCESS_TOKEN="mp-token")
  def test_delete_account_cancels_mp_preapproval(self) -> None:
    token = self.register(email="pro@tarifa.mx")["token"]
    user = User.objects.get(email="pro@tarifa.mx")
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.mp_preapproval_id = "pre-123"
    profile.save(update_fields=["mp_preapproval_id"])

    with patch("accounts.views.requests.get") as get, patch(
      "accounts.views.requests.put"
    ) as put:
      get.return_value.status_code = 200
      get.return_value.ok = True
      get.return_value.json.return_value = {"status": "authorized"}
      put.return_value.ok = True

      response = self.post_json(
        "/api/auth/account/delete",
        {"password": "secreto123", "confirm": "ELIMINAR"},
        token,
      )

    self.assertEqual(response.status_code, 200, response.content)
    put.assert_called_once()
    self.assertEqual(put.call_args.kwargs["json"], {"status": "cancelled"})
    self.assertFalse(User.objects.filter(email="pro@tarifa.mx").exists())

  @override_settings(MP_ACCESS_TOKEN="mp-token")
  def test_delete_account_aborts_if_mp_cancel_fails(self) -> None:
    token = self.register(email="pro-falla@tarifa.mx")["token"]
    user = User.objects.get(email="pro-falla@tarifa.mx")
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.mp_preapproval_id = "pre-456"
    profile.save(update_fields=["mp_preapproval_id"])

    with patch("accounts.views.requests.get") as get, patch(
      "accounts.views.requests.put"
    ) as put:
      get.return_value.status_code = 200
      get.return_value.ok = True
      get.return_value.json.return_value = {"status": "authorized"}
      put.return_value.ok = False
      put.return_value.status_code = 500

      response = self.post_json(
        "/api/auth/account/delete",
        {"password": "secreto123", "confirm": "ELIMINAR"},
        token,
      )

    self.assertEqual(response.status_code, 502)
    self.assertTrue(User.objects.filter(email="pro-falla@tarifa.mx").exists())
    self.assertTrue(Profile.objects.filter(user__email="pro-falla@tarifa.mx").exists())

  def test_purge_contact_messages_respects_cutoff(self) -> None:
    old = ContactMessage.objects.create(
      email="viejo@example.com", message="Mensaje viejo que ya cumplió su plazo."
    )
    ContactMessage.objects.filter(pk=old.pk).update(
      created_at=timezone.now() - timedelta(days=800)
    )
    recent = ContactMessage.objects.create(
      email="nuevo@example.com", message="Mensaje reciente que debe conservarse."
    )

    call_command("purge_contact_messages", days=730, verbosity=0)

    self.assertFalse(ContactMessage.objects.filter(pk=old.pk).exists())
    self.assertTrue(ContactMessage.objects.filter(pk=recent.pk).exists())

  @override_settings(INSIGHTS_TOKEN="soporte-test")
  def test_contact_form_stores_message_and_is_listed_with_token(self) -> None:
    bad = self.post_json(
      "/api/contact",
      {"email": "no-es-correo", "message": "muy corto"},
    )
    self.assertEqual(bad.status_code, 400)

    ok = self.post_json(
      "/api/contact",
      {
        "name": "Ana",
        "email": "ana@example.com",
        "message": "Necesito ayuda con mi cuenta y con el pago del plan.",
        "page": "/contacto",
      },
    )
    self.assertEqual(ok.status_code, 201, ok.content)
    self.assertEqual(ContactMessage.objects.count(), 1)

    honeypot = self.post_json(
      "/api/contact",
      {
        "email": "bot@example.com",
        "message": "Este mensaje es suficientemente largo para pasar el filtro.",
        "website": "https://spam.example.com",
      },
    )
    self.assertEqual(honeypot.status_code, 201)
    self.assertEqual(ContactMessage.objects.count(), 1)

    unauthorized = self.client.get("/api/contact/messages")
    self.assertEqual(unauthorized.status_code, 401)
    listed = self.client.get(
      "/api/contact/messages", HTTP_X_INSIGHTS_TOKEN="soporte-test"
    )
    self.assertEqual(listed.status_code, 200)
    payload = listed.json()
    self.assertEqual(payload["total"], 1)
    self.assertEqual(payload["unhandled"], 1)
    self.assertEqual(payload["messages"][0]["email"], "ana@example.com")

    message_id = payload["messages"][0]["id"]
    marked = self.client.post(
      f"/api/contact/messages/{message_id}",
      data=json.dumps({"handled": True}),
      content_type="application/json",
      HTTP_X_INSIGHTS_TOKEN="soporte-test",
    )
    self.assertEqual(marked.status_code, 200, marked.content)
    self.assertEqual(ContactMessage.objects.get(pk=message_id).handled, True)

  @override_settings(
    EMAIL_DELIVERY_CONFIGURED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CONTACT_EMAIL="soporte@tarifa.test",
  )
  def test_contact_form_sends_reply_to_when_email_configured(self) -> None:
    response = self.post_json(
      "/api/contact",
      {
        "name": "Ana",
        "email": "ana@example.com",
        "message": "Necesito ayuda con el cobro de mi suscripción Pro.",
      },
    )
    self.assertEqual(response.status_code, 201, response.content)
    self.assertEqual(len(mail.outbox), 1)
    self.assertEqual(mail.outbox[0].to, ["soporte@tarifa.test"])
    self.assertEqual(mail.outbox[0].reply_to, ["ana@example.com"])

  @override_settings(
    EMAIL_DELIVERY_CONFIGURED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PUBLIC_SITE_URL="https://tarifa.test",
  )
  def test_password_reset_sends_working_link(self) -> None:
    self.register(email="reset@tarifa.mx")
    response = self.post_json(
      "/api/auth/password/reset", {"email": "reset@tarifa.mx"}
    )
    self.assertEqual(response.status_code, 200, response.content)
    self.assertEqual(len(mail.outbox), 1)
    self.assertIn("https://tarifa.test/cuenta#/reset/", mail.outbox[0].body)
    self.assertIn("24 horas", mail.outbox[0].body)

  @override_settings(
    EMAIL_DELIVERY_CONFIGURED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PUBLIC_SITE_URL="https://tarifa.test",
  )
  @patch("accounts.views.send_mail", side_effect=RuntimeError("Resend caído"))
  def test_password_reset_does_not_500_on_delivery_error(self, _send) -> None:
    self.register(email="reset-falla@tarifa.mx")
    response = self.post_json(
      "/api/auth/password/reset", {"email": "reset-falla@tarifa.mx"}
    )
    self.assertEqual(response.status_code, 200, response.content)

  @override_settings(
    RESEND_API_KEY="re_test_key",
    RESEND_API_URL="https://api.resend.com/emails",
    EMAIL_TIMEOUT=10,
    DEFAULT_FROM_EMAIL="Tarifapp <onboarding@resend.dev>",
  )
  def test_resend_backend_posts_email_payload(self) -> None:
    message = mail.EmailMessage(
      subject="Restablece tu contraseña",
      body="Enlace de prueba",
      from_email="Tarifapp <onboarding@resend.dev>",
      to=["ana@example.com"],
      reply_to=["soporte@example.com"],
    )
    with patch("tarifa.email_backend.requests.post") as post:
      post.return_value.status_code = 200
      sent = ResendEmailBackend().send_messages([message])

    self.assertEqual(sent, 1)
    post.assert_called_once()
    args, kwargs = post.call_args
    self.assertEqual(args[0], "https://api.resend.com/emails")
    self.assertEqual(kwargs["headers"]["Authorization"], "Bearer re_test_key")
    self.assertEqual(kwargs["json"]["to"], ["ana@example.com"])
    self.assertEqual(kwargs["json"]["reply_to"], ["soporte@example.com"])
    self.assertEqual(kwargs["json"]["subject"], "Restablece tu contraseña")

  @override_settings(RESEND_API_KEY="re_test_key")
  def test_resend_backend_reports_api_rejection(self) -> None:
    message = mail.EmailMessage(
      subject="Hola",
      body="Prueba",
      from_email="Tarifapp <onboarding@resend.dev>",
      to=["ana@example.com"],
    )
    with patch("tarifa.email_backend.requests.post") as post:
      post.return_value.status_code = 403
      post.return_value.json.return_value = {"message": "Domain not verified"}
      with self.assertRaises(RuntimeError):
        ResendEmailBackend().send_messages([message])
      self.assertEqual(
        ResendEmailBackend(fail_silently=True).send_messages([message]), 0
      )

  @override_settings(RESEND_API_KEY="")
  def test_resend_backend_requires_api_key(self) -> None:
    message = mail.EmailMessage(
      subject="Hola",
      body="Prueba",
      from_email="Tarifapp <onboarding@resend.dev>",
      to=["ana@example.com"],
    )
    with self.assertRaises(RuntimeError):
      ResendEmailBackend().send_messages([message])
    self.assertEqual(
      ResendEmailBackend(fail_silently=True).send_messages([message]), 0
    )
