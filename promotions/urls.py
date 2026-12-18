from django.urls import include, path
from rest_framework.routers import DefaultRouter

from promotions.views import (
    AdminBannerViewSet,
    AdminCouponViewSet,
    BannerListAPIView,
)

app_name = "promotions"

admin_router = DefaultRouter()
admin_router.register("admin/coupons", AdminCouponViewSet, basename="admin-coupon")
admin_router.register("admin/banners", AdminBannerViewSet, basename="admin-banner")

urlpatterns = [
    path("banners/", BannerListAPIView.as_view(), name="banner-list"),
    path("", include(admin_router.urls)),
]
