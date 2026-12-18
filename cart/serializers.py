from decimal import Decimal
from rest_framework import serializers

from cart.models import Cart, CartItem
from cart.services import get_available_stock
from catalog.models import Product, ProductVariant
from catalog.serializers import _get_ordered_images
from core.utils import build_media_url
from promotions.serializers import CouponSummarySerializer
from promotions.services import resolve_cart_coupon_discount


class CartItemSerializer(serializers.ModelSerializer):
    """Read serializer for cart line items matching CartDrawer and CartPage needs."""

    product_id = serializers.UUIDField(source="product.id", read_only=True)
    slug = serializers.CharField(source="product.slug", read_only=True)
    name = serializers.CharField(source="product.name", read_only=True)
    brand = serializers.CharField(source="product.brand.name", read_only=True)
    model_number = serializers.CharField(source="product.model_number", read_only=True)
    sku = serializers.SerializerMethodField()
    variant_id = serializers.UUIDField(source="variant.id", read_only=True, default=None)
    variant_name = serializers.SerializerMethodField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    previous_price = serializers.DecimalField(
        source="product.previous_price",
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    image = serializers.SerializerMethodField()
    stock_status = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = [
            "id",
            "product_id",
            "slug",
            "name",
            "brand",
            "model_number",
            "sku",
            "variant_id",
            "variant_name",
            "unit_price",
            "previous_price",
            "quantity",
            "line_total",
            "image",
            "stock_status",
            "available_quantity",
        ]

    def get_sku(self, obj):
        return obj.variant.sku if obj.variant_id else obj.product.sku

    def get_variant_name(self, obj):
        return obj.variant.variant_name if obj.variant_id else None

    def get_image(self, obj):
        images = _get_ordered_images(obj.product)
        if not images:
            return None
        return build_media_url(self.context.get("request"), images[0].image)

    def get_stock_status(self, obj):
        target = obj.variant if obj.variant_id else obj.product
        inv = getattr(target, "inventory", None)
        return inv.stock_status if inv else "out_of_stock"

    def get_available_quantity(self, obj):
        return get_available_stock(obj.product, obj.variant)


class CartSerializer(serializers.ModelSerializer):
    """Read serializer for Cart with calculated item count, subtotal, and totals."""

    items = CartItemSerializer(many=True, read_only=True)
    item_count = serializers.SerializerMethodField()
    subtotal = serializers.SerializerMethodField()
    discount_amount = serializers.SerializerMethodField()
    total_after_discount = serializers.SerializerMethodField()
    coupon = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = [
            "id",
            "session_token",
            "items",
            "item_count",
            "subtotal",
            "coupon",
            "discount_amount",
            "total_after_discount",
        ]

    def _subtotal_decimal(self, obj):
        return sum((item.line_total for item in obj.items.all()), Decimal("0.00"))

    def _discount_decimal(self, obj):
        subtotal = self._subtotal_decimal(obj)
        _, discount = resolve_cart_coupon_discount(coupon=obj.coupon, subtotal=subtotal)
        return discount

    def get_item_count(self, obj):
        return sum(item.quantity for item in obj.items.all())

    def get_subtotal(self, obj):
        return f"{self._subtotal_decimal(obj):.2f}"

    def get_coupon(self, obj):
        if not obj.coupon_id:
            return None
        return CouponSummarySerializer(obj.coupon).data

    def get_discount_amount(self, obj):
        return f"{self._discount_decimal(obj):.2f}"

    def get_total_after_discount(self, obj):
        total = max(Decimal("0.00"), self._subtotal_decimal(obj) - self._discount_decimal(obj))
        return f"{total:.2f}"


class AddCartItemSerializer(serializers.Serializer):
    """Write serializer for adding a product (and optional variant) to Cart."""

    product_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    quantity = serializers.IntegerField(min_value=1, default=1)

    def validate(self, attrs):
        product = (
            Product.objects.select_related("inventory")
            .filter(pk=attrs["product_id"], is_active=True)
            .first()
        )
        if not product:
            raise serializers.ValidationError({"product_id": "Product not found or inactive."})

        variant = None
        if attrs.get("variant_id"):
            variant = (
                ProductVariant.objects.select_related("inventory")
                .filter(pk=attrs["variant_id"], product=product, is_active=True)
                .first()
            )
            if not variant:
                raise serializers.ValidationError(
                    {"variant_id": "Variant not found for this product."}
                )

        attrs["product"] = product
        attrs["variant"] = variant
        return attrs


class UpdateCartItemSerializer(serializers.Serializer):
    """Write serializer for updating cart item quantity (0 removes the item)."""

    quantity = serializers.IntegerField(min_value=0)


class CartMergeSerializer(serializers.Serializer):
    """Optional session_token body fallback alongside X-Cart-Session header."""

    session_token = serializers.UUIDField(required=False, allow_null=True)


class ApplyCouponSerializer(serializers.Serializer):
    """Validate coupon code payload for cart promo application."""

    code = serializers.CharField(max_length=40)
