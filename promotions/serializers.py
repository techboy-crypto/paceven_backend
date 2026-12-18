from rest_framework import serializers

from core.utils import build_media_url
from promotions.models import Banner, Coupon


class BannerSerializer(serializers.ModelSerializer):
    """Serializer for homepage HeroSlider slides and PromoBento cards."""

    image = serializers.SerializerMethodField()

    class Meta:
        model = Banner
        fields = [
            "id",
            "placement",
            "slot_key",
            "eyebrow",
            "title",
            "subtitle",
            "specs",
            "price",
            "previous_price",
            "discount_text",
            "cta_label",
            "cta_url",
            "image",
            "image_alt",
            "layout",
            "theme",
            "sort_order",
        ]

    def get_image(self, obj):
        return build_media_url(self.context.get("request"), obj.image)


class CouponSummarySerializer(serializers.ModelSerializer):
    """Lightweight promotional coupon summary attached to a cart."""

    class Meta:
        model = Coupon
        fields = ["code", "discount_type", "value", "label", "min_order_amount"]


class AdminCouponSerializer(serializers.ModelSerializer):
    """Staff-only CRUD serializer for promotional coupons."""

    class Meta:
        model = Coupon
        fields = [
            "id",
            "code",
            "discount_type",
            "value",
            "label",
            "min_order_amount",
            "max_uses",
            "used_count",
            "valid_from",
            "valid_to",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "used_count", "created_at", "updated_at"]

    def validate_value(self, value):
        if value <= 0:
            raise serializers.ValidationError("Discount value must be greater than zero.")
        return value


class AdminBannerSerializer(serializers.ModelSerializer):
    """Staff-only CRUD serializer for HeroSlider and PromoBento banners."""

    class Meta:
        model = Banner
        fields = [
            "id",
            "placement",
            "slot_key",
            "eyebrow",
            "title",
            "subtitle",
            "specs",
            "price",
            "previous_price",
            "discount_text",
            "cta_label",
            "cta_url",
            "image",
            "image_alt",
            "layout",
            "theme",
            "linked_product",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
