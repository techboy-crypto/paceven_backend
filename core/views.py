from decimal import Decimal
import logging
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import Count, Q, Sum
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.views import APIView

from catalog.models import Brand, Category, Product
from content.models import CallbackRequest, ContactInquiry
from core.responses import APIResponse
from inventory.models import Inventory
from orders.models import Order
from reviews.models import Review

logger = logging.getLogger("core")
User = get_user_model()


class HealthCheckAPIView(APIView):
    """Readiness check verifying API service and PostgreSQL database connectivity."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        responses={200: OpenApiResponse(description="Service and database readiness status")},
        description="Readiness check verifying API service and database connectivity.",
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:
            logger.error("Health check database probe failed: %s", exc)
            return APIResponse.error(
                message="Database connection failed.",
                errors={"database": "unavailable"},
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return APIResponse.success(
            data={
                "status": "healthy",
                "database": "connected",
            },
            message="Service is healthy",
        )


class AdminDashboardSummaryAPIView(APIView):
    """Aggregate storefront revenue, order counts, catalog stats, and low-stock alerts."""

    permission_classes = [IsAdminUser]

    @extend_schema(
        responses={200: OpenApiResponse(description="Admin dashboard KPIs and low-stock alerts")},
        description="Aggregate revenue, order counts, catalog totals, and inventory alerts.",
    )
    def get(self, request):
        revenue_agg = Order.objects.filter(
            status__in=[
                Order.Status.PAID,
                Order.Status.PROCESSING,
                Order.Status.SHIPPED,
                Order.Status.DELIVERED,
            ]
        ).aggregate(total_revenue=Sum("total"))
        total_revenue = revenue_agg["total_revenue"] or Decimal("0.00")

        order_counts = Order.objects.aggregate(
            total=Count("id"),
            pending=Count("id", filter=Q(status=Order.Status.PENDING)),
            paid=Count("id", filter=Q(status=Order.Status.PAID)),
            processing=Count("id", filter=Q(status=Order.Status.PROCESSING)),
            shipped=Count("id", filter=Q(status=Order.Status.SHIPPED)),
            delivered=Count("id", filter=Q(status=Order.Status.DELIVERED)),
            cancelled=Count("id", filter=Q(status=Order.Status.CANCELLED)),
        )

        low_stock_qs = (
            Inventory.objects.select_related("product", "variant__product")
            .filter(
                stock_status__in=[
                    Inventory.StockStatus.LOW_STOCK,
                    Inventory.StockStatus.OUT_OF_STOCK,
                ]
            )
            .order_by("quantity_on_hand")[:10]
        )
        low_stock_items = []
        for inv in low_stock_qs:
            if inv.variant_id:
                name = f"{inv.variant.product.name} ({inv.variant.variant_name})"
                sku = inv.variant.sku
            elif inv.product_id:
                name = inv.product.name
                sku = inv.product.sku
            else:
                name = "Unknown"
                sku = ""
            low_stock_items.append(
                {
                    "inventory_id": str(inv.id),
                    "name": name,
                    "sku": sku,
                    "stock_status": inv.stock_status,
                    "available_quantity": inv.available_quantity,
                    "low_stock_threshold": inv.low_stock_threshold,
                }
            )

        inv_counts = Inventory.objects.aggregate(
            low_stock_count=Count("id", filter=Q(stock_status=Inventory.StockStatus.LOW_STOCK)),
            out_of_stock_count=Count(
                "id", filter=Q(stock_status=Inventory.StockStatus.OUT_OF_STOCK)
            ),
        )

        return APIResponse.success(
            data={
                "revenue": f"{total_revenue:.2f}",
                "orders": order_counts,
                "catalog": {
                    "total_products": Product.objects.count(),
                    "active_products": Product.objects.filter(is_active=True).count(),
                    "categories": Category.objects.count(),
                    "brands": Brand.objects.count(),
                },
                "inventory_alerts": {
                    "low_stock_count": inv_counts["low_stock_count"],
                    "out_of_stock_count": inv_counts["out_of_stock_count"],
                    "items": low_stock_items,
                },
                "customers": {
                    "total_customers": User.objects.filter(is_staff=False).count(),
                },
                "leads": {
                    "open_inquiries": ContactInquiry.objects.filter(
                        status=ContactInquiry.Status.NEW
                    ).count(),
                    "open_callbacks": CallbackRequest.objects.filter(
                        status=CallbackRequest.Status.NEW
                    ).count(),
                    "pending_reviews": Review.objects.filter(is_approved=False).count(),
                },
            },
            message="Admin dashboard summary retrieved successfully",
        )
