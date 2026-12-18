from decimal import Decimal
from django.db import models
from django.db.models import Q
from core.models import BaseUUIDModel


class Banner(BaseUUIDModel):
    """Homepage HeroSlider slides and PromoBento promotional cards."""

    class Placement(models.TextChoices):
        HERO = "hero", "Hero Slider"
        BENTO = "bento", "Promo Bento"

    placement = models.CharField(max_length=20, choices=Placement.choices, default=Placement.HERO)
    slot_key = models.CharField(max_length=60, blank=True, default="")
    eyebrow = models.CharField(max_length=120, blank=True, default="")
    title = models.CharField(max_length=200)
    subtitle = models.TextField(blank=True, default="")
    specs = models.JSONField(default=list, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    previous_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    discount_text = models.CharField(max_length=80, blank=True, default="")
    cta_label = models.CharField(max_length=80, default="Shop Now")
    cta_url = models.CharField(max_length=255, default="/products")
    image = models.ImageField(upload_to="banners/", null=True, blank=True)
    image_alt = models.CharField(max_length=200, blank=True, default="")
    layout = models.CharField(max_length=40, blank=True, default="")
    theme = models.CharField(max_length=40, blank=True, default="")
    linked_product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="banners",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["placement", "sort_order", "created_at"]
        indexes = [
            models.Index(
                fields=["placement", "is_active", "sort_order"],
                name="banner_place_active_sort_idx",
            ),
        ]

    def __str__(self):
        return f"[{self.placement}] {self.title}"


class Coupon(BaseUUIDModel):
    """Server-validated promotional coupon and discount code."""

    class DiscountType(models.TextChoices):
        PERCENT = "percent", "Percentage"
        FIXED = "fixed", "Fixed Amount"

    code = models.CharField(max_length=40, unique=True, db_index=True)
    discount_type = models.CharField(
        max_length=16,
        choices=DiscountType.choices,
        default=DiscountType.PERCENT,
    )
    value = models.DecimalField(max_digits=10, decimal_places=2)
    label = models.CharField(max_length=160, blank=True, default="")
    min_order_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    used_count = models.PositiveIntegerField(default=0)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_to = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(value__gt=0), name="coupon_value_gt_0"),
            models.CheckConstraint(
                condition=Q(min_order_amount__gte=0),
                name="coupon_min_amount_gte_0",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} ({self.discount_type}:{self.value})"
