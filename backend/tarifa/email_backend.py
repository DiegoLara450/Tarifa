"""Backend de correo para Django usando la API HTTP de Resend.

Render bloquea los puertos SMTP tradicionales en varios planes, así que enviamos
por HTTPS (puerto 443) con la API de Resend. Solo usa la biblioteca `requests`,
que ya es dependencia del backend.
"""

from __future__ import annotations

import logging
from typing import Any

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

DEFAULT_RESEND_API_URL = "https://api.resend.com/emails"


class ResendEmailBackend(BaseEmailBackend):
    """Envía cada `EmailMessage` con `POST https://api.resend.com/emails`."""

    def __init__(self, fail_silently: bool = False, **kwargs: Any) -> None:
        super().__init__(fail_silently=fail_silently)
        self.api_key = str(getattr(settings, "RESEND_API_KEY", "") or "").strip()
        self.api_url = str(
            getattr(settings, "RESEND_API_URL", DEFAULT_RESEND_API_URL)
            or DEFAULT_RESEND_API_URL
        ).strip()
        self.timeout = int(getattr(settings, "EMAIL_TIMEOUT", 15) or 15)

    def send_messages(self, email_messages: list[Any]) -> int:
        if not email_messages:
            return 0
        sent = 0
        for message in email_messages:
            if self._send(message):
                sent += 1
        return sent

    def _send(self, message: Any) -> bool:
        if not self.api_key:
            error = RuntimeError("RESEND_API_KEY no está configurado.")
            if self.fail_silently:
                logger.warning("No se envió el correo: %s", error)
                return False
            raise error

        recipients = list(message.to)
        if not recipients:
            error = ValueError("El correo no tiene destinatarios.")
            if self.fail_silently:
                logger.warning("No se envió el correo: %s", error)
                return False
            raise error

        payload: dict[str, Any] = {
            "from": message.from_email or settings.DEFAULT_FROM_EMAIL,
            "to": recipients,
            "subject": message.subject,
            "text": message.body,
        }
        if message.reply_to:
            payload["reply_to"] = list(message.reply_to)
        if message.cc:
            payload["cc"] = list(message.cc)
        if message.bcc:
            payload["bcc"] = list(message.bcc)
        for content, mimetype in getattr(message, "alternatives", []) or []:
            if mimetype == "text/html":
                payload["html"] = content
                break

        try:
            response = requests.post(
                self.api_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException:
            logger.exception("No se pudo contactar a Resend para enviar el correo.")
            if self.fail_silently:
                return False
            raise

        if response.status_code >= 400:
            detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = str(
                        body.get("message") or body.get("error") or body
                    )[:300]
                else:
                    detail = str(body)[:300]
            except ValueError:
                detail = (response.text or "")[:300]
            logger.warning(
                "Resend rechazó un correo: %s %s", response.status_code, detail
            )
            if self.fail_silently:
                return False
            raise RuntimeError(
                f"Resend rechazó el correo ({response.status_code}): {detail}"
            )

        return True
