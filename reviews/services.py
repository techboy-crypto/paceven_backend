from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Avg, Count

from catalog.models import Product
from reviews.models import Review


@transaction.atomic
def recalculate_product_rating(product_id):
    """Recalculate and persist Product.rating and Product.review_count from approved reviews."""
    stats = Review.objects.filter(
        product_id=product_id,
        is_approved=True,
    ).aggregate(
        avg_rating=Avg("rating"),
        total_count=Count("id"),
    )
    raw_avg = stats["avg_rating"]
    count = stats["total_count"] or 0
    if raw_avg is None or count == 0:
        avg_decimal = Decimal("0.00")
    else:
        avg_decimal = Decimal(str(raw_avg)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    Product.objects.filter(pk=product_id).update(
        rating=avg_decimal,
        review_count=count,
    )
    return avg_decimal, count