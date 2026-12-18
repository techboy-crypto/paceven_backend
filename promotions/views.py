from rest_framework import viewsets
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAdminUser

from core.mixins import APIResponseModelViewSetMixin
from core.pagination import StandardPagination
from core.responses import APIResponse
from promotions.models import Banner, Coupon
from promotions.serializers import (
    AdminBannerSerializer,
    AdminCouponSerializer,
    BannerSerializer,
)


class BannerListAPIView(ListAPIView):
    """Return active HeroSlider and PromoBento banners, optionally filtered by placement."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BannerSerializer
    pagination_class = None

    def get_queryset(self):
        queryset = Banner.objects.filter(is_active=True).order_by("sort_order", "created_at")
        placement = self.request.query_params.get("placement", "").strip().lower()
        if placement in (Banner.Placement.HERO, Banner.Placement.BENTO):
            queryset = queryset.filter(placement=placement)
        return queryset

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Banners retrieved successfully",
        )


class AdminCouponViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for Coupon codes."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminCouponSerializer
    pagination_class = StandardPagination
    resource_name = "Coupon"
    queryset = Coupon.objects.all().order_by("-created_at")


class AdminBannerViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for HeroSlider & PromoBento banners."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminBannerSerializer
    pagination_class = StandardPagination
    resource_name = "Banner"
    queryset = Banner.objects.all().order_by("placement", "sort_order")
