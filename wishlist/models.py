from django.conf import settings
from django.db import models

from core.models import BaseUUIDModel


class Wishlist(BaseUUIDModel):
    """Customer saved wishlist container (one per user)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wishlist",
    )

    def __str__(self):
        return f"Wishlist<{self.user_id}>"


class WishlistItem(BaseUUIDModel):
    """Saved product inside a customer's Wishlist."""

    wishlist = models.ForeignKey(
        Wishlist,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["wishlist", "product"],
                name="uniq_wishlist_product",
            ),
        ]

    def __str__(self):
        return f"WishlistItem<{self.product.sku}>"
