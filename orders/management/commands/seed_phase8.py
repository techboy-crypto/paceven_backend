from decimal import Decimal
from django.core.management.base import BaseCommand

from orders.models import ShippingMethod

SHIPPING_METHODS = [
    {
        "code": "standard",
        "label": "Standard Courier Delivery (1–2 business days)",
        "description": "Reliable nationwide courier delivery across Kenya.",
        "cost": Decimal("500.00"),
        "sort_order": 1,
    },
    {
        "code": "express",
        "label": "Express Same-Day Nairobi Dispatch",
        "description": "Same-day dispatch within Nairobi Metro for orders placed before 2:00 p.m EAT.",
        "cost": Decimal("1200.00"),
        "sort_order": 2,
    },
    {
        "code": "pickup",
        "label": "Store Pickup — Tech Hub Plaza M2",
        "description": "Free pickup from Tech Hub Plaza M2, Kimathi Way, Nairobi CBD.",
        "cost": Decimal("0.00"),
        "sort_order": 3,
    },
]


class Command(BaseCommand):
    help = "Seed Phase 8 checkout shipping and store-pickup methods."

    def handle(self, *args, **options):
        for item in SHIPPING_METHODS:
            ShippingMethod.objects.update_or_create(
                code=item["code"],
                defaults={**item, "is_active": True},
            )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(SHIPPING_METHODS)} shipping methods.")
        )
