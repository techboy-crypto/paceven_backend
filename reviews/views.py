from django.http import Http404
from rest_framework import status
from rest_framework.generics import (
    ListAPIView,
    ListCreateAPIView,
    RetrieveUpdateDestroyAPIView,
    UpdateAPIView,
)
from rest_framework.permissions import IsAdminUser, IsAuthenticated, IsAuthenticatedOrReadOnly

from catalog.models import Product
from core.pagination import StandardPagination
from core.permissions import IsOwner
from core.responses import APIResponse
from reviews.models import Review
from reviews.serializers import (
    AdminReviewModerationSerializer,
    ReviewCreateSerializer,
    ReviewSerializer,
    ReviewUpdateSerializer,
)


class ProductReviewListCreateAPIView(ListCreateAPIView):
    """List approved product reviews (public) or submit a review (authenticated)."""

    permission_classes = [IsAuthenticatedOrReadOnly]
    pagination_class = StandardPagination

    def _get_product(self):
        product = Product.objects.filter(slug=self.kwargs["slug"], is_active=True).first()
        if not product:
            raise Http404("Product not found.")
        return product

    def get_serializer_class(self):
        if self.request.method == "POST":
            return ReviewCreateSerializer
        return ReviewSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Review.objects.none()
        product = self._get_product()
        return (
            Review.objects.select_related("product", "user")
            .filter(product=product, is_approved=True)
            .order_by("-created_at")
        )

    def create(self, request, *args, **kwargs):
        product = self._get_product()
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request, "product": product},
        )
        serializer.is_valid(raise_exception=True)
        review = serializer.save()
        return APIResponse.success(
            data=ReviewSerializer(review, context={"request": request}).data,
            message="Review submitted successfully",
            status_code=status.HTTP_201_CREATED,
        )


class ReviewDetailAPIView(RetrieveUpdateDestroyAPIView):
    """Retrieve, edit, or delete the authenticated customer's own review."""

    permission_classes = [IsAuthenticated, IsOwner]
    lookup_field = "pk"
    lookup_url_kwarg = "id"

    def get_queryset(self):
        return Review.objects.select_related("product", "user")

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return ReviewUpdateSerializer
        return ReviewSerializer

    def retrieve(self, request, *args, **kwargs):
        review = self.get_object()
        return APIResponse.success(
            data=ReviewSerializer(review, context={"request": request}).data,
            message="Review retrieved successfully",
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        review = self.get_object()
        serializer = self.get_serializer(review, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=ReviewSerializer(updated, context={"request": request}).data,
            message="Review updated successfully",
        )

    def destroy(self, request, *args, **kwargs):
        review = self.get_object()
        review.delete()
        return APIResponse.success(
            data=None,
            message="Review deleted successfully",
        )


class AdminReviewListAPIView(ListAPIView):
    """Staff-only review moderation queue listing."""

    permission_classes = [IsAdminUser]
    serializer_class = ReviewSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = Review.objects.select_related("product", "user").order_by("-created_at")
        approved = (self.request.query_params.get("is_approved") or "").strip().lower()
        if approved in ("true", "1"):
            qs = qs.filter(is_approved=True)
        elif approved in ("false", "0"):
            qs = qs.filter(is_approved=False)
        return qs


class AdminReviewModerationAPIView(UpdateAPIView):
    """Staff-only endpoint to approve or hide a customer product review."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminReviewModerationSerializer
    lookup_field = "pk"
    lookup_url_kwarg = "id"
    http_method_names = ["patch", "head", "options"]
    queryset = Review.objects.select_related("product", "user")

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=self.get_serializer(updated).data,
            message="Review moderation updated successfully",
        )