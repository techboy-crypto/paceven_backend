from django.contrib import admin
from payments.models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = [
        "transaction_id",
        "order",
        "user",
        "provider",
        "amount",
        "currency",
        "status",
        "created_at",
    ]
    list_filter = ["provider", "status", "currency"]
    search_fields = ["transaction_id", "provider_reference", "order__order_number", "user__email"]
