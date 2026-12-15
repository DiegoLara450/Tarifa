from django.urls import include, path

from accounts import views as account_views
from quotes import views as quote_views
from quotes.views import health, index, quote

urlpatterns = [
    path("", index),
    path("api/health", health),
    path("api/quote", quote),
    path("api/auth/", include("accounts.urls")),
    path("api/contact", account_views.contact),
    path("api/contact/messages", account_views.contact_messages),
    path(
      "api/contact/messages/<int:message_id>",
      account_views.contact_message_update,
    ),
    path("api/profile", account_views.profile),
    path("api/profile/cv", account_views.cv),
    path("api/profile/cv/file", account_views.cv_file),
    path("api/jobs/recommendations", account_views.recommendations),
    path("api/insights/overview", account_views.insights_overview),
    # Pagos / premium
    path("api/payments/link", quote_views.create_payment_link),
    path("api/payments/<str:token>", quote_views.get_payment_link),
    path("api/premium/subscription", quote_views.create_premium_subscription),
    path("api/premium/status", quote_views.sync_payment_status),
    path("api/plan/pass/checkout", quote_views.create_plan_pass_checkout),
    path("api/webhooks/mercadopago", quote_views.mercadopago_webhook),
    # Compatibilidad
    path("api/quotes/shared/<str:token>", quote_views.get_shared_quote),
    path("api/quotes/shared", quote_views.shared_quote),
    path("api/quotes/save", quote_views.save_quote),
    path("api/quotes/saved", quote_views.list_saved_quotes),
    path("api/quotes/export", quote_views.export_saved_quotes),
    path("api/quotes/legal", quote_views.legal_review),
]
