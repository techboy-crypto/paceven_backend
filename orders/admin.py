from django.contrib import admin
from orders.models import Order, OrderItem, ShippingMethod


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = [
        "product_name_snapshot",
        "sku_snapshot",
        "brand_snapshot",
        "unit_price",
        "quantity",
        "line_total",
    ]


@admin.register(ShippingMethod)
class ShippingMethodAdmin(admin.ModelAdmin):
    list_display = ["code", "label", "cost", "sort_order", "is_active"]
    list_filter = ["is_active"]
    ordering = ["sort_order"]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = [
        "order_number",
        "user",
        "status",
        "total",
        "shipping_method_label",
        "created_at",
    ]
    list_filter = ["status", "created_at"]
    search_fields = ["order_number", "customer_email", "customer_name", "user__email"]
    inlines = [OrderItemInline]
