from django.contrib import admin
from promotions.models import Banner, Coupon


@admin.register(Banner)
class BannerAdmin(admin.ModelAdmin):
    list_display = ["title", "placement", "slot_key", "theme", "sort_order", "is_active"]
    list_filter = ["placement", "is_active", "theme"]
    search_fields = ["title", "eyebrow", "slot_key"]
    ordering = ["placement", "sort_order"]


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = [
        "code",
        "discount_type",
        "value",
        "min_order_amount",
        "used_count",
        "max_uses",
        "is_active",
        "valid_to",
    ]
    list_filter = ["discount_type", "is_active"]
    search_fields = ["code", "label"]
    readonly_fields = ["used_count", "created_at", "updated_at"]
