from rest_framework import serializers

from catalog.models import Product, ProductVariant
from inventory.models import Inventory


class VariantAvailabilitySerializer(serializers.ModelSerializer):
    """Stock availability payload for an active ProductVariant."""

    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    quantity_on_hand = serializers.SerializerMethodField()
    reserved_quantity = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()
    stock_status = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "variant_name",
            "sku",
            "effective_price",
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "stock_status",
        ]

    def get_quantity_on_hand(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.quantity_on_hand if inv else 0

    def get_reserved_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.reserved_quantity if inv else 0

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.available_quantity if inv else 0

    def get_stock_status(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.stock_status if inv else "out_of_stock"


class ProductAvailabilitySerializer(serializers.ModelSerializer):
    """Real-time product and variant stock availability response."""

    product_id = serializers.UUIDField(source="id", read_only=True)
    quantity_on_hand = serializers.SerializerMethodField()
    reserved_quantity = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()
    stock_status = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()
    variants = VariantAvailabilitySerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = [
            "product_id",
            "slug",
            "sku",
            "name",
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "stock_status",
            "in_stock",
            "variants",
        ]

    def get_quantity_on_hand(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.quantity_on_hand if inv else 0

    def get_reserved_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.reserved_quantity if inv else 0

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.available_quantity if inv else 0

    def get_stock_status(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.stock_status if inv else "out_of_stock"

    def get_in_stock(self, obj):
        inv = getattr(obj, "inventory", None)
        return bool(inv and inv.available_quantity > 0)


class AdminInventorySerializer(serializers.ModelSerializer):
    """Staff-only inventory inspection & stock adjustment serializer."""

    product_id = serializers.UUIDField(source="product.id", read_only=True, default=None)
    variant_id = serializers.UUIDField(source="variant.id", read_only=True, default=None)
    target_name = serializers.SerializerMethodField()
    sku = serializers.SerializerMethodField()
    available_quantity = serializers.IntegerField(read_only=True)

    class Meta:
        model = Inventory
        fields = [
            "id",
            "product_id",
            "variant_id",
            "target_name",
            "sku",
            "quantity_on_hand",
            "reserved_quantity",
            "low_stock_threshold",
            "available_quantity",
            "stock_status",
            "updated_at",
        ]
        read_only_fields = ["id", "stock_status", "updated_at"]

    def get_target_name(self, obj):
        if obj.variant_id:
            return f"{obj.variant.product.name} ({obj.variant.variant_name})"
        if obj.product_id:
            return obj.product.name
        return "Unbound"

    def get_sku(self, obj):
        if obj.variant_id:
            return obj.variant.sku
        if obj.product_id:
            return obj.product.sku
        return ""

    def validate(self, attrs):
        on_hand = attrs.get(
            "quantity_on_hand",
            self.instance.quantity_on_hand if self.instance else 0,
        )
        reserved = attrs.get(
            "reserved_quantity",
            self.instance.reserved_quantity if self.instance else 0,
        )
        if reserved > on_hand:
            raise serializers.ValidationError(
                {"reserved_quantity": "Reserved quantity cannot exceed quantity_on_hand."}
            )
        return attrs
