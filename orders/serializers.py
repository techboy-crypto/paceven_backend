import uuid
from rest_framework import serializers

from accounts.models import ShippingAddress
from orders.models import Order, OrderItem, ShippingMethod
from orders.services import cancel_pending_order, place_order_from_cart


class ShippingMethodSerializer(serializers.ModelSerializer):
    """Public checkout shipping & pickup option serializer."""

    class Meta:
        model = ShippingMethod
        fields = ["id", "code", "label", "description", "cost"]


class OrderItemSerializer(serializers.ModelSerializer):
    """Immutable order line-item serializer."""

    product_id = serializers.UUIDField(source="product.id", read_only=True, default=None)
    variant_id = serializers.UUIDField(source="variant.id", read_only=True, default=None)

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product_id",
            "variant_id",
            "product_name_snapshot",
            "sku_snapshot",
            "brand_snapshot",
            "image_url_snapshot",
            "unit_price",
            "quantity",
            "line_total",
        ]


class OrderListSerializer(serializers.ModelSerializer):
    """Summary serializer for customer order history."""

    item_count = serializers.SerializerMethodField()
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "customer_name",
            "shipping_method_label",
            "subtotal",
            "discount_amount",
            "shipping_cost",
            "total",
            "coupon_code",
            "shipping_address_snapshot",
            "item_count",
            "items",
            "created_at",
        ]

    def get_item_count(self, obj):
        return sum(item.quantity for item in obj.items.all())


class OrderDetailSerializer(OrderListSerializer):
    """Detailed customer order serializer."""

    shipping_method = ShippingMethodSerializer(read_only=True)

    class Meta(OrderListSerializer.Meta):
        fields = [
            *OrderListSerializer.Meta.fields,
            "customer_email",
            "customer_phone",
            "shipping_method",
            "updated_at",
        ]


class OrderCreateSerializer(serializers.Serializer):
    """Validate checkout request (saved address_id or inline form) and place atomic order."""

    shipping_method = serializers.CharField()
    address_id = serializers.UUIDField(required=False, allow_null=True)
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    street = serializers.CharField(max_length=255, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, default="Kenya")
    postal_code = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")

    def validate_shipping_method(self, value):
        raw = str(value).strip()
        method = ShippingMethod.objects.filter(code__iexact=raw, is_active=True).first()
        if not method:
            try:
                parsed_uuid = uuid.UUID(raw)
                method = ShippingMethod.objects.filter(pk=parsed_uuid, is_active=True).first()
            except ValueError:
                method = None
        if not method:
            raise serializers.ValidationError("Selected shipping method is invalid or inactive.")
        return method

    def validate(self, attrs):
        request = self.context["request"]
        user = request.user
        address_id = attrs.get("address_id")

        if address_id:
            saved = ShippingAddress.objects.filter(pk=address_id, user=user).first()
            if not saved:
                raise serializers.ValidationError({"address_id": "Shipping address not found."})
            customer_name = (
                f"{attrs.get('first_name', '').strip()} {attrs.get('last_name', '').strip()}".strip()
                or saved.full_name
            )
            customer_email = (attrs.get("email") or user.email).strip()
            customer_phone = (attrs.get("phone") or saved.phone or getattr(user.profile, "phone", "") if hasattr(user, "profile") else saved.phone).strip()
            if not customer_phone:
                raise serializers.ValidationError({"phone": "Phone number is required."})
            snapshot = {
                "label": saved.label,
                "full_name": saved.full_name,
                "phone": customer_phone,
                "street": saved.street,
                "city": saved.city,
                "country": saved.country,
                "postal_code": saved.postal_code,
                "formatted": f"{saved.street}, {saved.city}, {saved.country} {saved.postal_code}".strip(),
            }
        else:
            first_name = (attrs.get("first_name") or "").strip()
            last_name = (attrs.get("last_name") or "").strip()
            customer_name = f"{first_name} {last_name}".strip()
            customer_email = (attrs.get("email") or user.email).strip()
            customer_phone = (attrs.get("phone") or "").strip()
            street = (attrs.get("street") or attrs.get("address") or "").strip()
            city = (attrs.get("city") or "").strip()
            country = (attrs.get("country") or "Kenya").strip()
            postal_code = (attrs.get("postal_code") or "").strip()

            errors = {}
            if not first_name:
                errors["first_name"] = "First name is required."
            if not last_name:
                errors["last_name"] = "Last name is required."
            if not customer_email:
                errors["email"] = "Valid email is required."
            if not customer_phone:
                errors["phone"] = "Phone number is required."
            if not street:
                errors["street"] = "Shipping address is required."
            if not city:
                errors["city"] = "City is required."
            if errors:
                raise serializers.ValidationError(errors)

            snapshot = {
                "label": "Checkout Address",
                "full_name": customer_name,
                "phone": customer_phone,
                "street": street,
                "city": city,
                "country": country,
                "postal_code": postal_code,
                "formatted": f"{street}, {city}, {country} {postal_code}".strip(),
            }

        attrs["resolved_checkout"] = {
            "shipping_method": attrs["shipping_method"],
            "customer_name": customer_name,
            "customer_email": customer_email,
            "customer_phone": customer_phone,
            "shipping_address_snapshot": snapshot,
        }
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        return place_order_from_cart(
            user=request.user,
            request=request,
            **validated_data["resolved_checkout"],
        )


class AdminOrderStatusUpdateSerializer(serializers.ModelSerializer):
    """Staff-only order fulfillment status transition serializer."""

    class Meta:
        model = Order
        fields = ["status"]

    def validate_status(self, value):
        if value not in Order.Status.values:
            raise serializers.ValidationError("Invalid order status.")
        return value

    def update(self, instance, validated_data):
        next_status = validated_data["status"]
        if (
            next_status == Order.Status.CANCELLED
            and instance.status == Order.Status.PENDING
        ):
            return cancel_pending_order(order=instance)
        instance.status = next_status
        instance.save(update_fields=["status", "updated_at"])
        return instance
