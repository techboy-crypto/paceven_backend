from django.urls import path

from reviews.views import (
    AdminReviewListAPIView,
    AdminReviewModerationAPIView,
    ProductReviewListCreateAPIView,
    ReviewDetailAPIView,
)

app_name = "reviews"

urlpatterns = [
    path(
        "products/<slug:slug>/reviews/",
        ProductReviewListCreateAPIView.as_view(),
        name="product-reviews",
    ),
    path(
        "reviews/<uuid:id>/",
        ReviewDetailAPIView.as_view(),
        name="review-detail",
    ),
    path(
        "admin/reviews/",
        AdminReviewListAPIView.as_view(),
        name="admin-review-list",
    ),
    path(
        "admin/reviews/<uuid:id>/",
        AdminReviewModerationAPIView.as_view(),
        name="admin-review-moderate",
    ),
]