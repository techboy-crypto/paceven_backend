from rest_framework import serializers

from orders.models import Order
from payments.models import Payment
from payments.services import initiate_order_payment


class PaymentMethodSerializer(serializers.Serializer):
    """Supported checkout payment method descriptor."""

    code = serializers.CharField()
    title = serializers.CharField()
    subtitle = serializers.CharField()
    supports_stk_push = serializers.BooleanField()


class PaymentSerializer(serializers.ModelSerializer):
    """Read serializer for initiated and polled Payment status."""

    order_number = serializers.CharField(source="order.order_number", read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id",
            "transaction_id",
            "order_number",
            "order_status",
            "provider",
            "amount",
            "currency",
            "status",
            "provider_reference",
            "raw_payload",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PaymentInitiateSerializer(serializers.Serializer):
    """Validate payment initiation payload for a customer-owned Order."""

    order_number = serializers.CharField()
    provider = serializers.ChoiceField(choices=Payment.Provider.choices)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )

    def validate_order_number(self, value):
        order = Order.objects.filter(order_number=value.strip()).first()
        if not order:
            raise serializers.ValidationError("Order not found.")
        return order

    def create(self, validated_data):
        request = self.context["request"]
        idem_key = (
            request.headers.get("Idempotency-Key")
            or validated_data.get("idempotency_key")
            or ""
        ).strip() or None

        payment, created = initiate_order_payment(
            order=validated_data["order_number"],
            user=request.user,
            provider=validated_data["provider"],
            phone=validated_data.get("phone", ""),
            idempotency_key=idem_key,
        )
        self._created = created
        return payment
