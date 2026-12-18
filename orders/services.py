from decimal import Decimal
import secrets
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from cart.models import Cart
from catalog.serializers import _get_ordered_images
from core.utils import build_media_url
from inventory.models import Inventory
from orders.models import Order, OrderItem
from promotions.models import Coupon
from promotions.services import calculate_coupon_discount, validate_coupon_for_subtotal


def _generate_unique_order_number():
    """Generate a unique human-readable order reference like DT-2026-4812."""
    year = timezone.now().year
    for _ in range(10):
        suffix = 1000 + secrets.randbelow(9000)
        candidate = f"DT-{year}-{suffix}"
        if not Order.objects.filter(order_number=candidate).exists():
            return candidate
    return f"DT-{year}-{secrets.token_hex(4).upper()}"


@transaction.atomic
def place_order_from_cart(
    *,
    user,
    shipping_method,
    customer_name,
    customer_email,
    customer_phone,
    shipping_address_snapshot,
    request=None,
):
    """
    Atomically validate cart items, lock & deduct inventory, create immutable
    Order + OrderItem snapshots, and clear the customer's cart.
    """
    cart = (
        Cart.objects.select_for_update()
        .filter(user=user)
        .prefetch_related(
            "items__product__brand",
            "items__product__images",
            "items__variant",
        )
        .first()
    )
    if not cart:
        raise ValidationError({"cart": "Your cart is empty."})

    cart_items = list(cart.items.select_related("product__brand", "variant").all())
    if not cart_items:
        raise ValidationError({"cart": "Your cart is empty."})

    # Lock inventory rows in deterministic primary-key order to prevent deadlocks
    product_ids = [item.product_id for item in cart_items if not item.variant_id]
    variant_ids = [item.variant_id for item in cart_items if item.variant_id]

    locked_inventories = list(
        Inventory.objects.select_for_update()
        .filter(product_id__in=product_ids)
        .order_by("id")
    ) + list(
        Inventory.objects.select_for_update()
        .filter(variant_id__in=variant_ids)
        .order_by("id")
    )
    inv_by_product = {inv.product_id: inv for inv in locked_inventories if inv.product_id}
    inv_by_variant = {inv.variant_id: inv for inv in locked_inventories if inv.variant_id}

    subtotal = Decimal("0.00")
    order_item_specs = []

    for cart_item in cart_items:
        product = cart_item.product
        variant = cart_item.variant
        if not product.is_active:
            raise ValidationError({"cart": f"'{product.name}' is no longer available."})
        if variant and not variant.is_active:
            raise ValidationError({"cart": f"Variant '{variant.variant_name}' is no longer available."})

        inv = inv_by_variant.get(variant.id) if variant else inv_by_product.get(product.id)
        if not inv or inv.available_quantity < cart_item.quantity:
            avail = inv.available_quantity if inv else 0
            raise ValidationError(
                {
                    "inventory": (
                        f"Insufficient stock for '{product.name}'. "
                        f"Requested {cart_item.quantity}, available {avail}."
                    )
                }
            )

        # Atomic conditional stock deduction
        updated = Inventory.objects.filter(
            pk=inv.pk,
            quantity_on_hand__gte=F("reserved_quantity") + cart_item.quantity,
        ).update(quantity_on_hand=F("quantity_on_hand") - cart_item.quantity)
        if updated != 1:
            raise ValidationError(
                {"inventory": f"Insufficient stock for '{product.name}'."}
            )
        inv.refresh_from_db()
        inv.save(update_fields=["stock_status", "updated_at"])

        unit_price = variant.effective_price if variant else product.price
        line_total = unit_price * cart_item.quantity
        subtotal += line_total

        images = _get_ordered_images(product)
        image_url = build_media_url(request, images[0].image) if images else ""

        product_name = product.name
        if variant:
            product_name = f"{product.name} ({variant.variant_name})"

        order_item_specs.append(
            {
                "product": product,
                "variant": variant,
                "product_name_snapshot": product_name[:255],
                "sku_snapshot": variant.sku if variant else product.sku,
                "brand_snapshot": product.brand.name,
                "image_url_snapshot": image_url or "",
                "unit_price": unit_price,
                "quantity": cart_item.quantity,
                "line_total": line_total,
            }
        )

    discount_amount = Decimal("0.00")
    applied_coupon = None
    coupon_code = ""
    if cart.coupon_id:
        locked_coupon = Coupon.objects.select_for_update().get(pk=cart.coupon_id)
        validate_coupon_for_subtotal(coupon=locked_coupon, subtotal=subtotal)
        discount_amount = calculate_coupon_discount(coupon=locked_coupon, subtotal=subtotal)
        if locked_coupon.max_uses is not None:
            updated = Coupon.objects.filter(
                pk=locked_coupon.pk,
                used_count__lt=locked_coupon.max_uses,
            ).update(used_count=F("used_count") + 1)
            if updated != 1:
                raise ValidationError(
                    {"code": "This coupon has reached its maximum usage limit."}
                )
        else:
            Coupon.objects.filter(pk=locked_coupon.pk).update(used_count=F("used_count") + 1)
        applied_coupon = locked_coupon
        coupon_code = locked_coupon.code

    shipping_cost = shipping_method.cost
    total = max(Decimal("0.00"), subtotal - discount_amount + shipping_cost)

    order = Order.objects.create(
        order_number=_generate_unique_order_number(),
        user=user,
        shipping_method=shipping_method,
        coupon=applied_coupon,
        status=Order.Status.PENDING,
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
        shipping_address_snapshot=shipping_address_snapshot,
        shipping_method_label=shipping_method.label,
        subtotal=subtotal,
        discount_amount=discount_amount,
        shipping_cost=shipping_cost,
        total=total,
        coupon_code=coupon_code,
    )

    OrderItem.objects.bulk_create(
        [OrderItem(order=order, **spec) for spec in order_item_specs]
    )

    cart.items.all().delete()
    if cart.coupon_id:
        cart.coupon = None
        cart.save(update_fields=["coupon", "updated_at"])
    return order


@transaction.atomic
def cancel_pending_order(*, order):
    """Cancel a pending order and atomically restore deducted inventory."""
    locked_order = (
        Order.objects.select_for_update()
        .prefetch_related("items")
        .get(pk=order.pk)
    )
    if locked_order.status != Order.Status.PENDING:
        raise ValidationError(
            {"status": f"Cannot cancel order in '{locked_order.status}' status."}
        )

    for item in locked_order.items.all():
        inv = None
        if item.variant_id:
            inv = Inventory.objects.select_for_update().filter(variant_id=item.variant_id).first()
        elif item.product_id:
            inv = Inventory.objects.select_for_update().filter(product_id=item.product_id).first()

        if inv:
            inv.quantity_on_hand += item.quantity
            inv.save()

    locked_order.status = Order.Status.CANCELLED
    locked_order.save(update_fields=["status", "updated_at"])
    return locked_order
