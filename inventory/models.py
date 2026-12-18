from django.db import models
from django.db.models import F, Q

from core.models import BaseUUIDModel


class Inventory(BaseUUIDModel):
    """Authoritative stock levels and reservations for a Product or ProductVariant."""

    class StockStatus(models.TextChoices):
        IN_STOCK = "in_stock", "In stock"
        LOW_STOCK = "low_stock", "Low stock"
        OUT_OF_STOCK = "out_of_stock", "Out of stock"

    product = models.OneToOneField(
        "catalog.Product",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inventory",
    )
    variant = models.OneToOneField(
        "catalog.ProductVariant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inventory",
    )
    quantity_on_hand = models.PositiveIntegerField(default=0)
    reserved_quantity = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    stock_status = models.CharField(
        max_length=20,
        choices=StockStatus.choices,
        default=StockStatus.IN_STOCK,
        db_index=True,
    )

    class Meta:
        verbose_name_plural = "Inventories"
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(product__isnull=False) & Q(variant__isnull=True))
                    | (Q(product__isnull=True) & Q(variant__isnull=False))
                ),
                name="inventory_exactly_one_target",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__lte=F("quantity_on_hand")),
                name="inventory_reserved_lte_on_hand",
            ),
        ]

    def __str__(self):
        target = self.variant.sku if self.variant_id else (self.product.sku if self.product_id else "Unbound")
        return f"Inventory<{target}: {self.available_quantity} avail>"

    @property
    def available_quantity(self):
        return max(0, self.quantity_on_hand - self.reserved_quantity)

    def compute_stock_status(self):
        available = self.available_quantity
        if available <= 0:
            return self.StockStatus.OUT_OF_STOCK
        if available <= self.low_stock_threshold:
            return self.StockStatus.LOW_STOCK
        return self.StockStatus.IN_STOCK

    def save(self, *args, **kwargs):
        self.stock_status = self.compute_stock_status()
        super().save(*args, **kwargs)
