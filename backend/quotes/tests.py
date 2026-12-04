from __future__ import annotations

import json

from django.test import SimpleTestCase, TestCase, override_settings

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


@override_settings(ALLOWED_HOSTS=["testserver"])
class EndpointTests(TestCase):
    def test_health(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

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
