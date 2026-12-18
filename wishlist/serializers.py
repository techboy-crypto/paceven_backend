from rest_framework import serializers

from catalog.models import Product
from catalog.serializers import ProductSummarySerializer
from wishlist.models import WishlistItem


class WishlistItemSerializer(serializers.ModelSerializer):
    """Serializer wrapping ProductSummarySerializer for saved wishlist entries."""

    product = ProductSummarySerializer(read_only=True)

    class Meta:
        model = WishlistItem
        fields = ["id", "created_at", "product"]


class WishlistToggleSerializer(serializers.Serializer):
    """Validate target product ID for wishlist toggle."""

    product_id = serializers.UUIDField()

    def validate_product_id(self, value):
        product = Product.objects.filter(pk=value, is_active=True).first()
        if not product:
            raise serializers.ValidationError("Product not found or inactive.")
        return product
