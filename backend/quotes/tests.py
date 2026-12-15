from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from accounts.auth import issue_token
from accounts.models import Profile
from accounts.serializers import _plan_active

from quotes.legal import (
    LEGAL_DISCLAIMER,
    LegalReviewUnavailable,
    build_legal_queries,
    build_legal_review,
    sanitize_legal_context,
)
from quotes.models import QuoteEvent
from quotes.pricing import MIN_FEE, QuoteValidationError, calculate_quote

BASE_PAYLOAD = {
    "projectType": "identidad",
    "experience": "intermedio",
    "complexity": "alta",
    "urgency": "express",
    "rights": "local",
    "client": "empresa",
    "extraRounds": 2,
    "extras": ["manual", "mockups"],
    "invoice": True,
}


class PricingTests(SimpleTestCase):
    def test_full_quote_desglose(self) -> None:
        result = calculate_quote(BASE_PAYLOAD)

        self.assertEqual(result["hours"], {"project": 44, "extras": 16, "total": 60})
        self.assertEqual(result["base"], 9600)
        self.assertEqual(result["subtotal"], 25706)
        self.assertEqual(result["iva"], 4113)
        self.assertEqual(result["total"], 29819)
        self.assertEqual(result["deposit"], 14900)
        self.assertEqual(result["range"], {"low": 23650, "high": 30350})
        self.assertEqual(
            result["options"],
            {
                "baja": {
                    "subtotal": 23650,
                    "iva": 3784,
                    "total": 27434,
                    "deposit": 13700,
                },
                "recomendada": {
                    "subtotal": 25706,
                    "iva": 4113,
                    "total": 29819,
                    "deposit": 14900,
                },
                "alta": {
                    "subtotal": 30350,
                    "iva": 4856,
                    "total": 35206,
                    "deposit": 17600,
                },
            },
        )
        self.assertEqual(result["effectiveHourly"], 428)
        self.assertFalse(result["minimumApplied"])
        self.assertEqual(len(result["adjustments"]), 5)

    def test_minimum_fee(self) -> None:
        result = calculate_quote(
            {
                "projectType": "cartel",
                "experience": "inicial",
                "complexity": "sencilla",
                "urgency": "normal",
                "rights": "portafolio",
                "client": "particular",
                "extraRounds": 0,
                "extras": [],
                "invoice": False,
            }
        )

        self.assertTrue(result["minimumApplied"])
        self.assertEqual(result["subtotal"], MIN_FEE)
        self.assertEqual(result["total"], MIN_FEE)
        self.assertEqual(result["iva"], 0)
        self.assertEqual(result["options"]["recomendada"]["total"], MIN_FEE)
        self.assertEqual(result["options"]["recomendada"]["iva"], 0)

    def test_iva_opcional(self) -> None:
        payload = {**BASE_PAYLOAD, "invoice": False}
        result = calculate_quote(payload)
        self.assertEqual(result["iva"], 0)
        self.assertEqual(result["total"], result["subtotal"])

    def test_payload_invalido(self) -> None:
        with self.assertRaises(QuoteValidationError) as ctx:
            calculate_quote(
                {"projectType": "no-existe", "experience": 3, "extras": ["x"]}
            )
        fields = ctx.exception.fields
        self.assertIn("projectType", fields)
        self.assertIn("experience", fields)
        self.assertIn("complexity", fields)
        self.assertIn("extras", fields)

    def test_rondas_fuera_de_rango(self) -> None:
        with self.assertRaises(QuoteValidationError):
            calculate_quote({**BASE_PAYLOAD, "extraRounds": 9})

    def test_todo_el_catalogo_calcula(self) -> None:
        from .pricing import EXTRAS, PROJECTS

        base = {
            "experience": "intermedio",
            "complexity": "media",
            "urgency": "normal",
            "rights": "local",
            "client": "emprendimiento",
            "extraRounds": 0,
            "invoice": False,
        }
        for project_key, project in PROJECTS.items():
            with self.subTest(project=project_key):
                result = calculate_quote(
                    {**base, "projectType": project_key, "extras": []}
                )
                self.assertEqual(result["hours"]["project"], project["hours"])
                self.assertEqual(result["labels"]["projectType"], project["label"])
        for extra_key in EXTRAS:
            with self.subTest(extra=extra_key):
                result = calculate_quote(
                    {
                        **base,
                        "projectType": "proyecto-general",
                        "extras": [extra_key],
                    }
                )
                self.assertGreater(result["hours"]["extras"], 0)


@override_settings(ALLOWED_HOSTS=["testserver"])
class EndpointTests(TestCase):
    def test_health(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["database"], "sqlite")
        self.assertIn("features", data)
        self.assertIn("payments", data["features"])
        self.assertIn("email", data["features"])
        self.assertTrue(data["features"]["legalReview"])

    def test_quote_endpoint(self) -> None:
        response = self.client.post(
            "/api/quote",
            data=json.dumps(BASE_PAYLOAD),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 29819)
        self.assertEqual(QuoteEvent.objects.count(), 0)

    def test_quote_endpoint_records_only_explicit_submissions(self) -> None:
        response = self.client.post(
            "/api/quote",
            data=json.dumps({**BASE_PAYLOAD, "record": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(QuoteEvent.objects.count(), 1)
        event = QuoteEvent.objects.get()
        self.assertEqual(event.project_type, "identidad")
        self.assertEqual(event.total, 29819)
        self.assertEqual(event.extras, ["manual", "mockups"])

        # Un recálculo idéntico inmediato no duplica la muestra.
        self.client.post(
            "/api/quote",
            data=json.dumps({**BASE_PAYLOAD, "record": True}),
            content_type="application/json",
        )
        self.assertEqual(QuoteEvent.objects.count(), 1)

    def test_quote_endpoint_rechaza_json_invalido(self) -> None:
        response = self.client.post(
            "/api/quote", data="{", content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_quote_endpoint_valida_campos(self) -> None:
        response = self.client.post(
            "/api/quote",
            data=json.dumps({"projectType": "otro"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("fields", response.json())


@override_settings(
    LEGAL_SEARCH_PROVIDER="tavily",
    TAVILY_API_KEY="test-key",
    BRAVE_SEARCH_API_KEY="",
)
class LegalContextTests(SimpleTestCase):
    def test_sanitize_legal_context_drops_personal_data(self) -> None:
        cleaned = sanitize_legal_context(
            {
                "quoteInput": {
                    "projectType": "logotipo",
                    "rights": "cesion",
                    "client": "empresa",
                    "extras": ["manual", 42],
                    "invoice": True,
                    "name": "Ana",
                    "email": "ana@example.com",
                },
                "message": "mi correo es ana@example.com",
            }
        )
        self.assertEqual(cleaned["projectType"], "logotipo")
        self.assertEqual(cleaned["extras"], ["manual"])
        self.assertTrue(cleaned["invoice"])
        self.assertNotIn("name", cleaned)
        self.assertNotIn("email", cleaned)
        self.assertNotIn("message", cleaned)

    def test_legal_queries_include_rights_invoice_and_brand(self) -> None:
        queries = build_legal_queries(
            {
                "projectType": "identidad",
                "rights": "cesion",
                "client": "empresa",
                "extras": ["manual"],
                "invoice": True,
            }
        )
        text = " ".join(queries).lower()
        self.assertIn("derechos", text)
        self.assertIn("iva", text)
        self.assertIn("impi", text)

    @patch("quotes.legal._llm_review", return_value=None)
    @patch(
        "quotes.legal.collect_sources",
        return_value=[
            {
                "title": "Ley Federal del Derecho de Autor",
                "url": "https://www.diputados.gob.mx/LeyesBiblio/pdf/LFDA.pdf",
                "snippet": "Derechos patrimoniales y su cesión.",
            }
        ],
    )
    def test_build_legal_review_with_sources(self, _sources, _llm) -> None:
        review = build_legal_review(
            {
                "projectType": "logotipo",
                "rights": "cesion",
                "client": "empresa",
                "invoice": True,
                "extras": ["manual"],
            }
        )
        self.assertTrue(review["available"])
        self.assertEqual(review["disclaimer"], LEGAL_DISCLAIMER)
        self.assertEqual(len(review["sources"]), 1)
        self.assertGreaterEqual(len(review["points"]), 1)

    @patch("quotes.legal.collect_sources", return_value=[])
    def test_build_legal_review_without_sources_raises(self, _sources) -> None:
        with self.assertRaises(LegalReviewUnavailable):
            build_legal_review({"projectType": "logotipo"})


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    LEGAL_REVIEW_ENABLED=True,
    LEGAL_SEARCH_PROVIDER="tavily",
    TAVILY_API_KEY="test-key",
    BRAVE_SEARCH_API_KEY="",
    LEGAL_RATE_LIMIT_PER_MINUTE=6,
    LEGAL_RATE_LIMIT_PER_DAY=40,
    LEGAL_REVIEW_CACHE_SECONDS=0,
)
class LegalEndpointTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def _post(self, payload):
        return self.client.post(
            "/api/quotes/legal",
            data=json.dumps(payload),
            content_type="application/json",
        )

    @patch(
        "quotes.legal.build_legal_review_cached",
        return_value={
            "available": True,
            "summary": "Resumen con fuentes.",
            "points": ["Punto clave."],
            "sources": [{"title": "Fuente", "url": "https://example.com"}],
            "disclaimer": LEGAL_DISCLAIMER,
            "provider": "tavily",
        },
    )
    def test_legal_review_success_omits_personal_data(self, build_review) -> None:
        response = self._post(
            {
                "quoteInput": {
                    "projectType": "logotipo",
                    "rights": "cesion",
                    "invoice": True,
                    "name": "Ana",
                    "email": "ana@example.com",
                }
            }
        )
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertTrue(data["available"])
        self.assertEqual(data["summary"], "Resumen con fuentes.")

        sent_context = build_review.call_args.args[0]
        self.assertEqual(sent_context["projectType"], "logotipo")
        self.assertNotIn("name", sent_context)
        self.assertNotIn("email", sent_context)

    def test_legal_review_requires_brief(self) -> None:
        response = self._post({})
        self.assertEqual(response.status_code, 400)

    @override_settings(TAVILY_API_KEY="", BRAVE_SEARCH_API_KEY="")
    def test_legal_review_without_search_uses_official_sources(self) -> None:
        response = self._post(
            {"quoteInput": {"projectType": "logotipo", "invoice": True}}
        )
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertTrue(data["available"])
        self.assertEqual(data["provider"], "local")
        self.assertGreaterEqual(len(data["sources"]), 3)
        urls = [source["url"] for source in data["sources"]]
        self.assertTrue(any("diputados.gob.mx" in url for url in urls))
        self.assertIn("Contexto legal orientativo", data["disclaimer"])

    @patch(
        "quotes.legal.build_legal_review_cached",
        side_effect=LegalReviewUnavailable("sin fuentes"),
    )
    def test_legal_review_without_sources_returns_503(self, _build) -> None:
        response = self._post({"quoteInput": {"projectType": "logotipo"}})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.json()["available"])

    @patch(
        "quotes.legal.build_legal_review_cached",
        return_value={
            "available": True,
            "summary": "Resumen.",
            "points": ["Punto."],
            "sources": [{"title": "Fuente", "url": "https://example.com"}],
            "disclaimer": LEGAL_DISCLAIMER,
            "provider": "tavily",
        },
    )
    @override_settings(LEGAL_RATE_LIMIT_PER_MINUTE=1, LEGAL_RATE_LIMIT_PER_DAY=100)
    def test_legal_review_rate_limit(self, _build) -> None:
        first = self._post({"quoteInput": {"projectType": "logotipo"}})
        self.assertEqual(first.status_code, 200)
        second = self._post({"quoteInput": {"projectType": "logotipo"}})
        self.assertEqual(second.status_code, 429)


class DailyPassTests(SimpleTestCase):
    def test_pass_active_with_future_until(self) -> None:
        profile = Profile(plan="pass", plan_active_until=timezone.now() + timedelta(hours=1))
        self.assertTrue(_plan_active(profile))

    def test_pass_inactive_after_expiry(self) -> None:
        profile = Profile(plan="pass", plan_active_until=timezone.now() - timedelta(hours=1))
        self.assertFalse(_plan_active(profile))

    def test_legacy_pass_without_until_stays_active(self) -> None:
        profile = Profile(plan="pass", plan_active_until=None)
        self.assertTrue(_plan_active(profile))


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    MERCADO_PAGO_WEBHOOK_SECRET="",
    MP_ACCESS_TOKEN="test-token",
)
class DailyPassWebhookTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="comprador", password="secreto123")
        self.profile = Profile.objects.create(user=self.user, display_name="Comprador")

    def test_pass_payment_approved_activates_24_hours(self) -> None:
        before = timezone.now()
        fake_response = Mock(ok=True)
        fake_response.json.return_value = {
            "status": "approved",
            "external_reference": f"plan:pass:user:{self.user.id}:token123",
        }
        with patch("quotes.views.requests.get", return_value=fake_response):
            response = self.client.post(
                "/api/webhooks/mercadopago?topic=payment&data.id=999001",
                data="{}",
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pass")
        self.assertIsNotNone(self.profile.plan_active_until)
        self.assertGreater(self.profile.plan_active_until, before + timedelta(hours=23))
        self.assertLess(self.profile.plan_active_until, before + timedelta(hours=25))
        self.assertTrue(_plan_active(self.profile))

    def test_pass_renewal_extends_from_current_until(self) -> None:
        current_until = timezone.now() + timedelta(hours=5)
        self.profile.plan = "pass"
        self.profile.plan_active_until = current_until
        self.profile.save(update_fields=["plan", "plan_active_until", "updated_at"])
        fake_response = Mock(ok=True)
        fake_response.json.return_value = {
            "status": "approved",
            "external_reference": f"plan:pass:user:{self.user.id}:token456",
        }
        with patch("quotes.views.requests.get", return_value=fake_response):
            self.client.post(
                "/api/webhooks/mercadopago?topic=payment&data.id=999002",
                data="{}",
                content_type="application/json",
            )
        self.profile.refresh_from_db()
        self.assertEqual(
            self.profile.plan_active_until,
            current_until + timedelta(hours=24),
        )


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    MERCADO_PAGO_WEBHOOK_SECRET="",
    MP_ACCESS_TOKEN="test-token",
)
class ProSubscriptionWebhookTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="suscriptor", password="secreto123")
        self.profile = Profile.objects.create(user=self.user, display_name="Suscriptor")
        self.preapproval_id = "preapproval-123"
        self.profile.mp_preapproval_id = self.preapproval_id
        self.profile.save(update_fields=["mp_preapproval_id", "updated_at"])

    @staticmethod
    def _json_response(payload):
        response = Mock(ok=True)
        response.json.return_value = payload
        return response

    def _preapproval_payload(self, *, status="authorized", next_payment=None):
        payload = {
            "id": self.preapproval_id,
            "status": status,
            "external_reference": f"plan:pro:user:{self.user.id}",
        }
        if next_payment is not None:
            payload["next_payment_date"] = next_payment.isoformat()
        return payload

    def test_authorized_preapproval_activates_pro(self) -> None:
        next_payment = timezone.now() + timedelta(days=30)
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(
                self._preapproval_payload(next_payment=next_payment)
            ),
        ):
            response = self.client.post(
                f"/api/webhooks/mercadopago?topic=subscription_preapproval&data.id={self.preapproval_id}",
                data="{}",
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pro")
        self.assertTrue(self.profile.mp_subscriber)
        self.assertEqual(
            self.profile.plan_active_until,
            next_payment + timedelta(days=5),
        )

    def test_authorized_payment_renews_pro_without_double_extension(self) -> None:
        next_payment = timezone.now() + timedelta(days=30)
        authorized = {
            "id": 555,
            "preapproval_id": self.preapproval_id,
            "external_reference": f"plan:pro:user:{self.user.id}",
            "payment": {"status": "approved"},
        }

        def fake_get(url, **_kwargs):
            if "/authorized_payments/" in url:
                return self._json_response(authorized)
            if "/preapproval/" in url:
                return self._json_response(
                    self._preapproval_payload(next_payment=next_payment)
                )
            self.fail(f"URL inesperada: {url}")

        with patch("quotes.views.requests.get", side_effect=fake_get):
            for _ in range(2):
                response = self.client.post(
                    "/api/webhooks/mercadopago?topic=subscription_authorized_payment&data.id=555",
                    data="{}",
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pro")
        self.assertTrue(self.profile.mp_subscriber)
        self.assertEqual(
            self.profile.plan_active_until,
            next_payment + timedelta(days=5),
        )

    def test_cancelled_preapproval_keeps_paid_period(self) -> None:
        paid_until = timezone.now() + timedelta(days=10)
        self.profile.plan = "pro"
        self.profile.mp_subscriber = True
        self.profile.plan_active_until = paid_until
        self.profile.save(
            update_fields=["plan", "mp_subscriber", "plan_active_until", "updated_at"]
        )
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(
                self._preapproval_payload(status="cancelled")
            ),
        ):
            response = self.client.post(
                f"/api/webhooks/mercadopago?topic=subscription_preapproval&data.id={self.preapproval_id}",
                data="{}",
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pro")
        self.assertFalse(self.profile.mp_subscriber)
        self.assertEqual(self.profile.plan_active_until, paid_until)

    def test_cancelled_preapproval_after_expiry_revokes_pro(self) -> None:
        self.profile.plan = "pro"
        self.profile.mp_subscriber = True
        self.profile.plan_active_until = timezone.now() - timedelta(days=1)
        self.profile.save(
            update_fields=["plan", "mp_subscriber", "plan_active_until", "updated_at"]
        )
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(
                self._preapproval_payload(status="cancelled")
            ),
        ):
            response = self.client.post(
                f"/api/webhooks/mercadopago?topic=subscription_preapproval&data.id={self.preapproval_id}",
                data="{}",
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "free")
        self.assertFalse(self.profile.mp_subscriber)
        self.assertIsNone(self.profile.plan_active_until)

    def test_preapproval_maps_by_external_reference(self) -> None:
        self.profile.mp_preapproval_id = ""
        self.profile.save(update_fields=["mp_preapproval_id", "updated_at"])
        next_payment = timezone.now() + timedelta(days=30)
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(
                self._preapproval_payload(next_payment=next_payment)
            ),
        ):
            self.client.post(
                f"/api/webhooks/mercadopago?topic=subscription_preapproval&data.id={self.preapproval_id}",
                data="{}",
                content_type="application/json",
            )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.mp_preapproval_id, self.preapproval_id)
        self.assertEqual(self.profile.plan, "pro")
        self.assertTrue(self.profile.mp_subscriber)

    def test_rejected_authorized_payment_does_not_extend(self) -> None:
        current_until = timezone.now() + timedelta(days=10)
        self.profile.plan = "pro"
        self.profile.mp_subscriber = True
        self.profile.plan_active_until = current_until
        self.profile.save(
            update_fields=["plan", "mp_subscriber", "plan_active_until", "updated_at"]
        )
        authorized = {
            "id": 556,
            "preapproval_id": self.preapproval_id,
            "payment": {"status": "rejected"},
        }
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(authorized),
        ):
            self.client.post(
                "/api/webhooks/mercadopago?topic=subscription_authorized_payment&data.id=556",
                data="{}",
                content_type="application/json",
            )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan_active_until, current_until)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    MP_ACCESS_TOKEN="test-token",
    MP_WEBHOOK_URL="https://tarifapp-api-kqfd.onrender.com/api/webhooks/mercadopago",
    PUBLIC_SITE_URL="https://tretch.netlify.app",
)
class PaymentCheckoutAuthTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            username="pagos",
            email="pagos@example.com",
            password="secreto123",
        )
        self.profile = Profile.objects.create(user=self.user, display_name="Pagos")
        self.token = issue_token(self.user)
        self.auth = f"Bearer {self.token}"

    def _fake_post(self, payload):
        response = Mock(ok=True)
        response.json.return_value = payload
        return response

    def test_premium_checkout_uses_custom_bearer_token(self) -> None:
        fake = self._fake_post(
            {"id": "pre-999", "init_point": "https://mp.example/checkout"}
        )
        with patch("quotes.views.requests.post", return_value=fake) as post:
            response = self.client.post(
                "/api/premium/subscription",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["initPoint"], "https://mp.example/checkout")
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.mp_preapproval_id, "pre-999")
        sent = post.call_args.kwargs["json"]
        self.assertEqual(
            sent["external_reference"], f"plan:pro:user:{self.user.id}"
        )
        self.assertEqual(
            sent["notification_url"],
            "https://tarifapp-api-kqfd.onrender.com/api/webhooks/mercadopago",
        )
        self.assertEqual(
            sent["back_url"], "https://tretch.netlify.app/cuenta?plan=pro&pago=mp"
        )

    def test_premium_checkout_reuses_pending_preapproval(self) -> None:
        self.profile.mp_preapproval_id = "pre-existing"
        self.profile.save(update_fields=["mp_preapproval_id", "updated_at"])
        fake = Mock(ok=True)
        fake.json.return_value = {
            "id": "pre-existing",
            "status": "pending",
            "init_point": "https://mp.example/existing",
        }
        with patch("quotes.views.requests.get", return_value=fake), patch(
            "quotes.views.requests.post"
        ) as post:
            response = self.client.post(
                "/api/premium/subscription",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["reused"])
        self.assertEqual(
            response.json()["initPoint"], "https://mp.example/existing"
        )
        post.assert_not_called()

    def test_premium_checkout_rejects_active_subscription(self) -> None:
        self.profile.mp_preapproval_id = "pre-active"
        self.profile.save(update_fields=["mp_preapproval_id", "updated_at"])
        fake = Mock(ok=True)
        fake.json.return_value = {
            "id": "pre-active",
            "status": "authorized",
            "init_point": "https://mp.example/active",
        }
        with patch("quotes.views.requests.get", return_value=fake), patch(
            "quotes.views.requests.post"
        ) as post:
            response = self.client.post(
                "/api/premium/subscription",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 409)
        post.assert_not_called()

    def test_pass_checkout_uses_custom_bearer_token(self) -> None:
        fake = self._fake_post(
            {"id": "pref-999", "init_point": "https://mp.example/pass"}
        )
        with patch("quotes.views.requests.post", return_value=fake) as post:
            response = self.client.post(
                "/api/plan/pass/checkout",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["amountMxn"], 25)
        sent = post.call_args.kwargs["json"]
        self.assertTrue(
            sent["external_reference"].startswith(
                f"plan:pass:user:{self.user.id}:"
            )
        )
        self.assertEqual(
            sent["notification_url"],
            "https://tarifapp-api-kqfd.onrender.com/api/webhooks/mercadopago",
        )
        self.profile.refresh_from_db()
        token = sent["external_reference"].rsplit(":", 1)[1]
        self.assertEqual(self.profile.mp_pass_token, token)

    def test_payment_checkout_requires_token(self) -> None:
        for path in (
            "/api/premium/subscription",
            "/api/premium/status",
            "/api/plan/pass/checkout",
        ):
            response = self.client.post(
                path, data="{}", content_type="application/json"
            )
            self.assertEqual(response.status_code, 401)

    def test_status_syncs_authorized_preapproval(self) -> None:
        self.profile.mp_preapproval_id = "pre-sync"
        self.profile.save(update_fields=["mp_preapproval_id", "updated_at"])
        next_payment = timezone.now() + timedelta(days=30)
        fake = Mock(ok=True)
        fake.json.return_value = {
            "id": "pre-sync",
            "status": "authorized",
            "external_reference": f"plan:pro:user:{self.user.id}",
            "next_payment_date": next_payment.isoformat(),
        }
        with patch("quotes.views.requests.get", return_value=fake):
            response = self.client.post(
                "/api/premium/status",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["plan"], "pro")
        self.assertTrue(body["planActive"])
        self.assertTrue(body["mpSubscriber"])
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pro")
        self.assertEqual(
            self.profile.plan_active_until,
            next_payment + timedelta(days=5),
        )

    def test_status_syncs_approved_pass_payment(self) -> None:
        self.profile.mp_pass_token = "pass-token"
        self.profile.save(update_fields=["mp_pass_token", "updated_at"])
        fake = Mock(ok=True)
        fake.json.return_value = {
            "results": [
                {
                    "id": 777,
                    "status": "approved",
                    "external_reference": (
                        f"plan:pass:user:{self.user.id}:pass-token"
                    ),
                }
            ]
        }
        with patch("quotes.views.requests.get", return_value=fake) as get:
            response = self.client.post(
                "/api/premium/status",
                data="{}",
                content_type="application/json",
                HTTP_AUTHORIZATION=self.auth,
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["plan"], "pass")
        self.assertTrue(body["planActive"])
        self.assertEqual(
            get.call_args.kwargs["params"]["external_reference"],
            f"plan:pass:user:{self.user.id}:pass-token",
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pass")
        self.assertEqual(self.profile.mp_pass_token, "")


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    MERCADO_PAGO_WEBHOOK_SECRET="",
    MP_ACCESS_TOKEN="test-token",
)
class PassPaymentWebhookTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            username="pase", email="pase@example.com", password="secreto123"
        )
        self.profile = Profile.objects.create(user=self.user, plan="free")
        self.profile.mp_pass_token = "tok-pass"
        self.profile.save(update_fields=["mp_pass_token", "updated_at"])

    @staticmethod
    def _json_response(payload):
        response = Mock(ok=True)
        response.json.return_value = payload
        return response

    def _post_payment(self, status: str):
        payload = {
            "id": 888,
            "status": status,
            "external_reference": (
                f"plan:pass:user:{self.user.id}:tok-pass"
            ),
        }
        with patch(
            "quotes.views.requests.get",
            return_value=self._json_response(payload),
        ):
            return self.client.post(
                "/api/webhooks/mercadopago?topic=payment&data.id=888",
                data="{}",
                content_type="application/json",
            )

    def test_approved_pass_payment_activates_24_hours(self) -> None:
        before = timezone.now()
        response = self._post_payment("approved")
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "pass")
        self.assertTrue(_plan_active(self.profile))
        self.assertGreater(
            self.profile.plan_active_until,
            before + timedelta(hours=23),
        )
        self.assertEqual(self.profile.mp_pass_token, "")

    def test_pending_pass_payment_does_not_activate(self) -> None:
        response = self._post_payment("pending")
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, "free")
        self.assertIsNone(self.profile.plan_active_until)
