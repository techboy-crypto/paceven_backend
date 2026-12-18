from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.generics import CreateAPIView, ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from core.permissions import IsOwner, VerifyGatewaySignature
from core.responses import APIResponse
from payments.models import Payment
from payments.serializers import (
    PaymentInitiateSerializer,
    PaymentMethodSerializer,
    PaymentSerializer,
)
from payments.services import PAYMENT_METHODS_CATALOG, process_payment_webhook


class PaymentMethodListAPIView(ListAPIView):
    """List available payment methods (M-Pesa, Card, Pay on Delivery)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = PaymentMethodSerializer
    pagination_class = None

    def get_queryset(self):
        return PAYMENT_METHODS_CATALOG

    def list(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_queryset(), many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Payment methods retrieved successfully",
        )


class PaymentInitiateCreateAPIView(CreateAPIView):
    """Initiate payment for a customer-owned order with idempotency support."""

    permission_classes = [IsAuthenticated]
    serializer_class = PaymentInitiateSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.validated_data["order_number"]
        IsOwner().has_object_permission(request, self, order) or self.permission_denied(
            request, message="You do not own this order."
        )

        payment = serializer.save()
        created = getattr(serializer, "_created", True)
        return APIResponse.success(
            data=PaymentSerializer(payment, context={"request": request}).data,
            message="Payment initiated successfully" if created else "Existing payment returned",
            status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PaymentStatusRetrieveAPIView(RetrieveAPIView):
    """Poll payment status by transaction_id for the owning customer."""

    permission_classes = [IsAuthenticated, IsOwner]
    serializer_class = PaymentSerializer
    lookup_field = "transaction_id"

    def get_queryset(self):
        return Payment.objects.select_related("order")

    def retrieve(self, request, *args, **kwargs):
        payment = self.get_object()
        return APIResponse.success(
            data=self.get_serializer(payment).data,
            message="Payment status retrieved successfully",
        )


class PaymentWebhookAPIView(APIView):
    """Signed asynchronous payment gateway webhook handler."""

    permission_classes = [VerifyGatewaySignature]
    authentication_classes = []

    @extend_schema(
        request=dict,
        responses={200: OpenApiResponse(description="Idempotent webhook processing result")},
        description="Signed asynchronous payment gateway webhook callback.",
    )
    def post(self, request, provider):
        if provider not in Payment.Provider.values:
            return APIResponse.error(
                message="Unsupported payment provider.",
                errors={"provider": f"Unknown provider '{provider}'."},
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        payment, already_processed = process_payment_webhook(
            provider=provider,
            payload=request.data if isinstance(request.data, dict) else {},
        )
        return APIResponse.success(
            data={
                "payment": PaymentSerializer(payment, context={"request": request}).data,
                "idempotent_replay": already_processed,
            },
            message=(
                "Webhook already processed"
                if already_processed
                else "Webhook processed successfully"
            ),
        )
