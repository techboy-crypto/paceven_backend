from django.urls import path

from payments.views import (
    PaymentInitiateCreateAPIView,
    PaymentMethodListAPIView,
    PaymentStatusRetrieveAPIView,
    PaymentWebhookAPIView,
)

app_name = "payments"

urlpatterns = [
    path("payments/methods/", PaymentMethodListAPIView.as_view(), name="payment-methods"),
    path("payments/initiate/", PaymentInitiateCreateAPIView.as_view(), name="payment-initiate"),
    path(
        "payments/webhook/<str:provider>/",
        PaymentWebhookAPIView.as_view(),
        name="payment-webhook",
    ),
    path(
        "payments/<str:transaction_id>/status/",
        PaymentStatusRetrieveAPIView.as_view(),
        name="payment-status",
    ),
]
