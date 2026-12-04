from __future__ import annotations

import secrets
from functools import wraps
from typing import Any, Callable

from django.contrib.auth.models import User
from django.http import HttpRequest, JsonResponse

from .models import AuthToken


def issue_token(user: User) -> str:
    token, _ = AuthToken.objects.get_or_create(
        user=user, defaults={"key": secrets.token_urlsafe(32)}
    )
    return token.key


def rotate_token(user: User) -> str:
    AuthToken.objects.filter(user=user).delete()
    return AuthToken.objects.create(
        user=user, key=secrets.token_urlsafe(32)
    ).key


def token_from_request(request: HttpRequest) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        return header[7:].strip()
    if header.startswith("Token "):
        return header[6:].strip()
    return None


def user_from_request(request: HttpRequest) -> User | None:
    key = token_from_request(request)
    if not key:
        return None
    token = (
        AuthToken.objects.select_related("user")
        .filter(key=key)
        .first()
    )
    if not token or not token.user.is_active:
        return None
    return token.user


def token_required(
    view: Callable[..., JsonResponse],
) -> Callable[..., JsonResponse]:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> JsonResponse:
        user = user_from_request(request)
        if user is None:
            return JsonResponse(
                {"error": "Inicia sesión para continuar."}, status=401
            )
        request.user = user  # type: ignore[attr-defined]
        return view(request, *args, **kwargs)

    return wrapper
