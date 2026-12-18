from django.db.models import Prefetch
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.permissions import IsAuthenticated

from catalog.models import ProductImage
from core.responses import APIResponse
from wishlist.models import Wishlist, WishlistItem
from wishlist.serializers import WishlistItemSerializer, WishlistToggleSerializer


class WishlistListAPIView(ListAPIView):
    """List saved products in the authenticated customer's wishlist."""

    permission_classes = [IsAuthenticated]
    serializer_class = WishlistItemSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return WishlistItem.objects.none()
        wishlist, _ = Wishlist.objects.get_or_create(user=self.request.user)
        return (
            WishlistItem.objects.filter(wishlist=wishlist, product__is_active=True)
            .select_related(
                "product",
                "product__category",
                "product__subcategory",
                "product__leaf_category",
                "product__brand",
                "product__inventory",
            )
            .prefetch_related(
                Prefetch(
                    "product__images",
                    queryset=ProductImage.objects.order_by("sort_order", "created_at"),
                )
            )
            .order_by("-created_at")
        )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Wishlist retrieved successfully",
        )


class WishlistToggleAPIView(GenericAPIView):
    """Toggle a product in or out of the authenticated customer's wishlist."""

    permission_classes = [IsAuthenticated]
    serializer_class = WishlistToggleSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        product = serializer.validated_data["product_id"]

        wishlist, _ = Wishlist.objects.get_or_create(user=request.user)
        existing = WishlistItem.objects.filter(wishlist=wishlist, product=product).first()
        if existing:
            existing.delete()
            added = False
            msg = "Removed from wishlist"
        else:
            WishlistItem.objects.create(wishlist=wishlist, product=product)
            added = True
            msg = "Saved to wishlist"

        count = WishlistItem.objects.filter(wishlist=wishlist, product__is_active=True).count()
        return APIResponse.success(
            data={
                "added": added,
                "product_id": str(product.id),
                "wishlist_count": count,
            },
            message=msg,
        )


class WishlistClearAPIView(GenericAPIView):
    """Remove all saved products from the authenticated customer's wishlist."""

    permission_classes = [IsAuthenticated]
    serializer_class = WishlistItemSerializer

    def delete(self, request, *args, **kwargs):
        wishlist, _ = Wishlist.objects.get_or_create(user=request.user)
        wishlist.items.all().delete()
        return APIResponse.success(
            data={"wishlist_count": 0},
            message="Wishlist cleared successfully",
        )
