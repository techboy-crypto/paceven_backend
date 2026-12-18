import uuid
from django.db import transaction
from django.db.models import Prefetch
from rest_framework.exceptions import ValidationError

from cart.models import Cart, CartItem
from catalog.models import ProductImage
from core.permissions import parse_cart_session_header


def get_available_stock(product, variant=None):
    """Return available stock count for a product or specific variant."""
    target = variant if variant is not None else product
    inv = getattr(target, "inventory", None)
    return inv.available_quantity if inv else 0


def load_cart_with_items(cart):
    """Fetch a Cart with all item relations prefetched to avoid N+1 queries."""
    return (
        Cart.objects.filter(pk=cart.pk)
        .select_related("coupon")
        .prefetch_related(
            Prefetch(
                "items",
                queryset=CartItem.objects.select_related(
                    "product",
                    "product__brand",
                    "product__inventory",
                    "variant",
                    "variant__inventory",
                )
                .prefetch_related(
                    Prefetch(
                        "product__images",
                        queryset=ProductImage.objects.order_by("sort_order", "created_at"),
                    )
                )
                .order_by("created_at"),
            )
        )
        .get()
    )


def get_or_create_cart(request):
    """Resolve authenticated user's cart or guest X-Cart-Session cart."""
    if request.user and request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart, False

    session_uuid = parse_cart_session_header(request)
    if session_uuid:
        cart, created = Cart.objects.get_or_create(
            session_token=session_uuid,
            defaults={"user": None},
        )
        return cart, created

    new_token = uuid.uuid4()
    cart = Cart.objects.create(session_token=new_token)
    return cart, True


@transaction.atomic
def add_or_increment_cart_item(*, cart, product, variant=None, quantity=1):
    """Add a product/variant to cart or increment quantity within available stock."""
    if not product.is_active:
        raise ValidationError({"product_id": "This product is currently unavailable."})

    if variant is not None:
        if variant.product_id != product.id or not variant.is_active:
            raise ValidationError({"variant_id": "Invalid or inactive product variant."})

    available = get_available_stock(product, variant)
    if available <= 0:
        raise ValidationError({"quantity": "This item is currently out of stock."})

    existing = CartItem.objects.filter(cart=cart, product=product, variant=variant).first()
    desired_qty = (existing.quantity if existing else 0) + quantity

    if desired_qty > available:
        raise ValidationError(
            {
                "quantity": (
                    f"Only {available} unit(s) available in stock "
                    f"(you already have {existing.quantity if existing else 0} in cart)."
                )
            }
        )

    if existing:
        existing.quantity = desired_qty
        existing.save(update_fields=["quantity", "updated_at"])
        return existing

    return CartItem.objects.create(
        cart=cart,
        product=product,
        variant=variant,
        quantity=quantity,
    )


@transaction.atomic
def update_cart_item_quantity(*, item, quantity):
    """Update item quantity within available stock or delete if quantity is 0."""
    if quantity == 0:
        item.delete()
        return None

    available = get_available_stock(item.product, item.variant)
    if available <= 0:
        raise ValidationError({"quantity": "This item is currently out of stock."})
    if quantity > available:
        raise ValidationError(
            {"quantity": f"Only {available} unit(s) available in stock."}
        )

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return item


@transaction.atomic
def merge_guest_cart_into_user_cart(*, user, session_token):
    """Merge guest cart items into the authenticated user's cart on login."""
    user_cart, _ = Cart.objects.get_or_create(user=user)
    if not session_token:
        return load_cart_with_items(user_cart)

    guest_cart = (
        Cart.objects.filter(session_token=session_token, user__isnull=True)
        .prefetch_related(
            "items__product__inventory",
            "items__variant__inventory",
        )
        .first()
    )
    if not guest_cart:
        return load_cart_with_items(user_cart)

    for guest_item in guest_cart.items.all():
        if not guest_item.product.is_active:
            continue
        if guest_item.variant and not guest_item.variant.is_active:
            continue
        available = get_available_stock(guest_item.product, guest_item.variant)
        if available <= 0:
            continue

        existing = CartItem.objects.filter(
            cart=user_cart,
            product=guest_item.product,
            variant=guest_item.variant,
        ).first()
        merged_qty = min(
            available,
            (existing.quantity if existing else 0) + guest_item.quantity,
        )
        if merged_qty < 1:
            continue

        if existing:
            existing.quantity = merged_qty
            existing.save(update_fields=["quantity", "updated_at"])
        else:
            CartItem.objects.create(
                cart=user_cart,
                product=guest_item.product,
                variant=guest_item.variant,
                quantity=merged_qty,
            )

    if guest_cart.coupon_id and not user_cart.coupon_id:
        user_cart.coupon = guest_cart.coupon
        user_cart.save(update_fields=["coupon", "updated_at"])

    guest_cart.delete()
    return load_cart_with_items(user_cart)


@transaction.atomic
def apply_coupon_to_cart(*, cart, code):
    """Validate and attach a promotional coupon code to the active cart."""
    from decimal import Decimal
    from promotions.services import validate_coupon_for_subtotal

    refreshed = load_cart_with_items(cart)
    items = list(refreshed.items.all())
    if not items:
        raise ValidationError({"cart": "Add items to your cart before applying a coupon."})

    subtotal = sum((item.line_total for item in items), Decimal("0.00"))
    coupon = validate_coupon_for_subtotal(code=code, subtotal=subtotal)
    cart.coupon = coupon
    cart.save(update_fields=["coupon", "updated_at"])
    return load_cart_with_items(cart), coupon


@transaction.atomic
def remove_coupon_from_cart(*, cart):
    """Detach any active promotional coupon from the cart."""
    if cart.coupon_id:
        cart.coupon = None
        cart.save(update_fields=["coupon", "updated_at"])
    return load_cart_with_items(cart)
