from datetime import timedelta
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseUUIDModel


def default_cart_expiry():
    return timezone.now() + timedelta(days=30)


class Cart(BaseUUIDModel):
    """Shopping cart supporting both authenticated customers and guest session tokens."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="cart",
    )
    session_token = models.UUIDField(null=True, blank=True, unique=True, db_index=True)
    coupon = models.ForeignKey(
        "promotions.Coupon",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="carts",
    )
    expires_at = models.DateTimeField(null=True, blank=True, default=default_cart_expiry)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(user__isnull=False) | Q(session_token__isnull=False),
                name="cart_has_user_or_session",
            ),
        ]

    def __str__(self):
        if self.user_id:
            return f"Cart<user={self.user_id}>"
        return f"Cart<session={self.session_token}>"


class CartItem(BaseUUIDModel):
    """Line item inside a Cart referencing a Product and optional ProductVariant."""

    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.CASCADE,
        related_name="cart_items",
    )
    variant = models.ForeignKey(
        "catalog.ProductVariant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cart_items",
    )
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["cart", "product"],
                condition=Q(variant__isnull=True),
                name="uniq_cart_product_no_variant",
            ),
            models.UniqueConstraint(
                fields=["cart", "product", "variant"],
                condition=Q(variant__isnull=False),
                name="uniq_cart_product_variant",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="cart_item_quantity_gte_1",
            ),
        ]

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"

    @property
    def unit_price(self):
        if self.variant_id:
            return self.variant.effective_price
        return self.product.price

    @property
    def line_total(self):
        return self.unit_price * self.quantity
