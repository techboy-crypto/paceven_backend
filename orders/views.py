from rest_framework import filters, status, viewsets
from rest_framework.generics import (
    GenericAPIView,
    ListAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
)
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated

from core.mixins import APIResponseModelViewSetMixin
from core.pagination import StandardPagination
from core.permissions import IsOwner
from core.responses import APIResponse
from orders.models import Order, ShippingMethod
from orders.serializers import (
    AdminOrderStatusUpdateSerializer,
    OrderCreateSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    ShippingMethodSerializer,
)
from orders.services import cancel_pending_order


class OrderPagination(StandardPagination):
    """Standard pagination with order-history message."""

    message = "Orders retrieved successfully"


class ShippingMethodListAPIView(ListAPIView):
    """Return active delivery and store-pickup methods for Checkout."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ShippingMethodSerializer
    pagination_class = None

    def get_queryset(self):
        return ShippingMethod.objects.filter(is_active=True).order_by("sort_order", "cost")

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Shipping methods retrieved successfully",
        )


class OrderListCreateAPIView(ListCreateAPIView):
    """List authenticated customer's order history or place a new atomic order."""

    permission_classes = [IsAuthenticated]
    pagination_class = OrderPagination

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Order.objects.none()
        return (
            Order.objects.filter(user=self.request.user)
            .select_related("shipping_method")
            .prefetch_related("items")
            .order_by("-created_at")
        )

    def get_serializer_class(self):
        if self.request.method == "POST":
            return OrderCreateSerializer
        return OrderListSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        detail = OrderDetailSerializer(order, context={"request": request}).data
        return APIResponse.success(
            data=detail,
            message="Order placed successfully",
            status_code=status.HTTP_201_CREATED,
        )


class OrderDetailRetrieveAPIView(RetrieveAPIView):
    """Retrieve a single customer-owned order by order_number."""

    permission_classes = [IsAuthenticated, IsOwner]
    serializer_class = OrderDetailSerializer
    lookup_field = "order_number"

    def get_queryset(self):
        return Order.objects.select_related("shipping_method").prefetch_related("items")

    def retrieve(self, request, *args, **kwargs):
        order = self.get_object()
        return APIResponse.success(
            data=self.get_serializer(order).data,
            message="Order retrieved successfully",
        )


class OrderCancelAPIView(GenericAPIView):
    """Cancel a pending customer-owned order and restore deducted stock."""

    permission_classes = [IsAuthenticated, IsOwner]
    serializer_class = OrderDetailSerializer
    lookup_field = "order_number"

    def get_queryset(self):
        return Order.objects.select_related("shipping_method").prefetch_related("items")

    def post(self, request, *args, **kwargs):
        order = self.get_object()
        cancelled = cancel_pending_order(order=order)
        return APIResponse.success(
            data=self.get_serializer(cancelled).data,
            message="Order cancelled successfully",
        )


class AdminOrderViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only order listing and fulfillment status management ViewSet."""

    permission_classes = [IsAdminUser]
    pagination_class = OrderPagination
    http_method_names = ["get", "patch", "head", "options"]
    resource_name = "Order"
    filter_backends = [filters.SearchFilter]
    search_fields = ["order_number", "customer_name", "customer_email", "customer_phone"]

    def get_queryset(self):
        qs = (
            Order.objects.select_related("shipping_method", "user", "coupon")
            .prefetch_related("items")
            .order_by("-created_at")
        )
        status_param = (self.request.query_params.get("status") or "").strip().lower()
        if status_param and status_param in Order.Status.values:
            qs = qs.filter(status=status_param)
        return qs

    def get_serializer_class(self):
        if self.action in ("update", "partial_update"):
            return AdminOrderStatusUpdateSerializer
        if self.action == "retrieve":
            return OrderDetailSerializer
        return OrderListSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return APIResponse.success(
            data=OrderDetailSerializer(updated, context={"request": request}).data,
            message="Order status updated successfully",
        )
