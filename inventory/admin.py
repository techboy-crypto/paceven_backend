from django.contrib import admin
from inventory.models import Inventory


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "product",
        "variant",
        "quantity_on_hand",
        "reserved_quantity",
        "low_stock_threshold",
        "stock_status",
    ]
    list_filter = ["stock_status"]
    search_fields = ["product__sku", "product__name", "variant__sku"]
