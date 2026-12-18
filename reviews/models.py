from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseUUIDModel


class Review(BaseUUIDModel):
    """Customer product review with 1-5 rating and approval moderation flag."""

    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    author_name = models.CharField(max_length=120)
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField()
    is_approved = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "user"],
                name="uniq_review_product_user",
            ),
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5),
                name="review_rating_1_to_5",
            ),
        ]
        indexes = [
            models.Index(
                fields=["product", "is_approved", "-created_at"],
                name="review_prod_appr_idx",
            ),
        ]

    def __str__(self):
        return f"{self.product.sku} - {self.rating}★ by {self.author_name}"