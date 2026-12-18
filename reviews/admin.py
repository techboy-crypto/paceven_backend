from django.contrib import admin
from reviews.models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["product", "user", "author_name", "rating", "is_approved", "created_at"]
    list_filter = ["rating", "is_approved", "created_at"]
    search_fields = ["product__name", "product__sku", "author_name", "comment", "user__email"]
    readonly_fields = ["created_at", "updated_at"]