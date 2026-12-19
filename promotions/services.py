from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from promotions.models import Coupon


def validate_coupon_for_subtotal(*, coupon=None, code=None, subtotal=Decimal("0.00"), now=None):
    """
    Validate coupon eligibility (active, validity window, usage limit, minimum spend)
    against the provided order/cart subtotal and return the Coupon instance.
    """
    if coupon is None:
        normalized = str(code or "").strip().upper()
        if not normalized:
            raise ValidationError({"code": "Please enter a promo code."})
        coupon = Coupon.objects.filter(code__iexact=normalized).first()
        if not coupon:
            raise ValidationError({"code": "Invalid promo code. Try PACE10, SAVE500, or TECH2026."})

    current_time = now or timezone.now()
    if not coupon.is_active:
        raise ValidationError({"code": "This coupon code is no longer active."})
    if coupon.valid_from and current_time < coupon.valid_from:
        raise ValidationError({"code": "This coupon code is not yet valid."})
    if coupon.valid_to and current_time > coupon.valid_to:
        raise ValidationError({"code": "This coupon code has expired."})
    if coupon.max_uses is not None and coupon.used_count >= coupon.max_uses:
        raise ValidationError({"code": "This coupon has reached its maximum usage limit."})
    if subtotal < coupon.min_order_amount:
        raise ValidationError(
            {
                "code": (
                    f"Minimum order amount of KSh {coupon.min_order_amount:,.2f} "
                    f"is required to use '{coupon.code}'."
                )
            }
        )
    return coupon


def calculate_coupon_discount(*, coupon, subtotal):
    """Calculate the capped monetary discount for a valid coupon and subtotal."""
    if not coupon or subtotal <= Decimal("0.00"):
        return Decimal("0.00")

    if coupon.discount_type == Coupon.DiscountType.PERCENT:
        discount = (subtotal * coupon.value / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        discount = Decimal(coupon.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return min(subtotal, max(Decimal("0.00"), discount))


def resolve_cart_coupon_discount(*, coupon, subtotal):
    """
    Evaluate an attached cart coupon non-destructively for read serialization.
    Returns (coupon_or_none, discount_amount).
    """
    if not coupon or subtotal <= Decimal("0.00"):
        return coupon, Decimal("0.00")
    try:
        validate_coupon_for_subtotal(coupon=coupon, subtotal=subtotal)
    except ValidationError:
        return coupon, Decimal("0.00")
    return coupon, calculate_coupon_discount(coupon=coupon, subtotal=subtotal)
