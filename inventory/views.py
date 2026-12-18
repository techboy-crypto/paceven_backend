from django.db.models import Prefetch
from rest_framework.generics import RetrieveAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAdminUser

from catalog.models import Product, ProductVariant
from core.responses import APIResponse
from inventory.models import Inventory
from inventory.serializers import AdminInventorySerializer, ProductAvailabilitySerializer


class ProductAvailabilityRetrieveAPIView(RetrieveAPIView):
    """Return real-time stock quantities and status for a product and its variants."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductAvailabilitySerializer
    lookup_field = "slug"

    def get_queryset(self):
        return (
            Product.objects.filter(is_active=True)
            .select_related("inventory")
            .prefetch_related(
                Prefetch(
                    "variants",
                    queryset=ProductVariant.objects.filter(is_active=True)
                    .select_related("inventory")
                    .order_by("variant_name"),
                )
            )
        )

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return APIResponse.success(
            data=serializer.data,
            message="Product availability retrieved successfully",
        )


class AdminInventoryRetrieveUpdateAPIView(RetrieveUpdateAPIView):
    """Staff-only endpoint to inspect or update stock levels and thresholds."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminInventorySerializer
    lookup_field = "pk"
    lookup_url_kwarg = "id"

    def get_queryset(self):
        return Inventory.objects.select_related("product", "variant__product")

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        return APIResponse.success(
            data=self.get_serializer(instance).data,
            message="Inventory retrieved successfully",
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(updated).data,
            message="Inventory updated successfully",
        )
