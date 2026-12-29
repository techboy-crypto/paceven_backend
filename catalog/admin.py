from django.contrib import admin
from catalog.models import Brand, Category, Product, ProductImage, ProductVariant


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 0


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "parent", "wp_id", "is_shortcut", "sort_order", "is_active"]
    list_filter = ["is_active", "is_shortcut", "parent"]
    search_fields = ["name", "slug", "wp_id"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["sort_order", "name"]


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "wp_id", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name", "slug", "wp_id"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["name"]


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "sku",
        "wp_id",
        "brand",
        "category",
        "price",
        "is_new",
        "is_popular",
        "is_bestseller",
        "is_active",
    ]
    list_filter = ["is_active", "is_new", "is_popular", "is_bestseller", "brand", "category"]
    search_fields = ["name", "slug", "sku", "model_number", "wp_id"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ProductImageInline, ProductVariantInline]
