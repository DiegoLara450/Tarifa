from django.urls import path

from . import views

urlpatterns = [
    path("session", views.session),
    path("register", views.register),
    path("login", views.login),
    path("logout", views.logout),
    path("account/delete", views.delete_account),
    path("password/reset", views.password_reset_request),
    path("password/reset/confirm", views.password_reset_confirm),
]