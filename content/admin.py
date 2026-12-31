from django.contrib import admin
from content.models import (
    BlogCategory,
    BlogPost,
    CallbackRequest,
    ContactInquiry,
    NotificationLog,
    StoreContactInfo,
)


@admin.register(BlogCategory)
class BlogCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "sort_order", "is_active"]
    prepopulated_fields = {"slug": ("name",)}
    list_filter = ["is_active"]


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "author_name", "is_featured", "is_published", "published_at"]
    list_filter = ["category", "is_featured", "is_published"]
    search_fields = ["title", "short_title", "excerpt", "author_name"]
    prepopulated_fields = {"slug": ("title",)}


@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    list_display = ["subject", "name", "email", "status", "created_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["name", "email", "subject", "message"]


@admin.register(CallbackRequest)
class CallbackRequestAdmin(admin.ModelAdmin):
    list_display = ["name", "phone", "topic", "status", "created_at"]
    list_filter = ["status", "topic", "created_at"]
    search_fields = ["name", "phone", "topic"]


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ["channel", "recipient", "subject", "status", "created_at"]
    list_filter = ["channel", "status", "created_at"]
    search_fields = ["recipient", "subject", "error_message"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(StoreContactInfo)
class StoreContactInfoAdmin(admin.ModelAdmin):
    list_display = ["address", "phone_number", "email_address", "updated_at"]
    search_fields = ["address", "phone_number", "email_address"]
    readonly_fields = ["created_at", "updated_at"]
