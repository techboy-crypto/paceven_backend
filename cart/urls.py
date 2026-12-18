from django.urls import path

from cart.views import (
    CartApplyCouponAPIView,
    CartClearAPIView,
    CartItemCreateAPIView,
    CartItemDetailAPIView,
    CartMergeAPIView,
    CartRemoveCouponAPIView,
    CartRetrieveAPIView,
)

app_name = "cart"

urlpatterns = [
    path("cart/", CartRetrieveAPIView.as_view(), name="cart-detail"),
    path("cart/items/", CartItemCreateAPIView.as_view(), name="cart-item-add"),
    path("cart/items/<uuid:item_id>/", CartItemDetailAPIView.as_view(), name="cart-item-detail"),
    path("cart/clear/", CartClearAPIView.as_view(), name="cart-clear"),
    path("cart/merge/", CartMergeAPIView.as_view(), name="cart-merge"),
    path("cart/apply-coupon/", CartApplyCouponAPIView.as_view(), name="cart-apply-coupon"),
    path("cart/remove-coupon/", CartRemoveCouponAPIView.as_view(), name="cart-remove-coupon"),
]
