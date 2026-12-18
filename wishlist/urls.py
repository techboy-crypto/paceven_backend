from django.urls import path

from wishlist.views import (
    WishlistClearAPIView,
    WishlistListAPIView,
    WishlistToggleAPIView,
)

app_name = "wishlist"

urlpatterns = [
    path("wishlist/", WishlistListAPIView.as_view(), name="wishlist-list"),
    path("wishlist/toggle/", WishlistToggleAPIView.as_view(), name="wishlist-toggle"),
    path("wishlist/clear/", WishlistClearAPIView.as_view(), name="wishlist-clear"),
]
