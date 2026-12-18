from decimal import Decimal
from django.core.management.base import BaseCommand

from promotions.models import Coupon


DEFAULT_COUPONS = [
    {
        "code": "DUKA10",
        "discount_type": Coupon.DiscountType.PERCENT,
        "value": Decimal("10.00"),
        "label": "10% Storewide Discount",
        "min_order_amount": Decimal("0.00"),
        "is_active": True,
    },
    {
        "code": "SAVE500",
        "discount_type": Coupon.DiscountType.FIXED,
        "value": Decimal("500.00"),
        "label": "KSh 500 Off",
        "min_order_amount": Decimal("0.00"),
        "is_active": True,
    },
    {
        "code": "TECH2026",
        "discount_type": Coupon.DiscountType.PERCENT,
        "value": Decimal("5.00"),
        "label": "5% Tech Member Bonus",
        "min_order_amount": Decimal("0.00"),
        "is_active": True,
    },
]


class Command(BaseCommand):
    help = "Seed Phase 10 promotional coupons idempotently."

    def handle(self, *args, **options):
        for entry in DEFAULT_COUPONS:
            Coupon.objects.update_or_create(
                code=entry["code"],
                defaults={
                    "discount_type": entry["discount_type"],
                    "value": entry["value"],
                    "label": entry["label"],
                    "min_order_amount": entry["min_order_amount"],
                    "is_active": entry["is_active"],
                },
            )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(DEFAULT_COUPONS)} promotional coupons.")
        )
