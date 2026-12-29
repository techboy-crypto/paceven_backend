from decimal import Decimal
from django.db import models
from django.db.models import Q
from core.models import BaseUUIDModel


class Category(BaseUUIDModel):
    """3-level hierarchical product category taxonomy and homepage shortcut cards."""

    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    description = models.TextField(blank=True, default="")
    image = models.ImageField(upload_to="categories/", null=True, blank=True)
    gradient_css = models.CharField(max_length=255, blank=True, default="")
    is_shortcut = models.BooleanField(default=False, db_index=True)
    shortcut_label = models.CharField(max_length=100, blank=True, default="")
    shortcut_sort_order = models.PositiveSmallIntegerField(default=0)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    wp_id = models.BigIntegerField(null=True, blank=True, unique=True, db_index=True)
    wp_parent_id = models.BigIntegerField(null=True, blank=True)
    wp_image_id = models.BigIntegerField(null=True, blank=True)
    wp_image_url = models.URLField(max_length=500, blank=True, default="")
    wp_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ["sort_order", "name"]
        indexes = [
            models.Index(fields=["parent", "sort_order"], name="cat_parent_sort_idx"),
            models.Index(fields=["is_shortcut", "shortcut_sort_order"], name="cat_shortcut_idx"),
        ]

    def __str__(self):
        return self.name

    def get_breadcrumbs(self):
        """Return ordered ancestor chain from root category down to self."""
        trail = []
        current = self
        seen = set()
        while current is not None and current.pk not in seen:
            seen.add(current.pk)
            trail.append({"id": str(current.id), "name": current.name, "slug": current.slug})
            current = current.parent
        trail.reverse()
        return trail


class Brand(BaseUUIDModel):
    """Authorized hardware and electronics manufacturer brand."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=130, unique=True, db_index=True)
    logo = models.ImageField(upload_to="brands/", null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    wp_id = models.BigIntegerField(null=True, blank=True, unique=True, db_index=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Product(BaseUUIDModel):
    """Core electronics product listing with structured specs and merchandising flags."""

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    subcategory = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="subcategory_products",
    )
    leaf_category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="leaf_products",
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        related_name="products",
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=260, unique=True, db_index=True)
    sku = models.CharField(max_length=64, unique=True, db_index=True)
    model_number = models.CharField(max_length=120, blank=True, default="")
    price = models.DecimalField(max_digits=12, decimal_places=2)
    previous_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    short_description = models.TextField(blank=True, default="")
    full_description = models.TextField(blank=True, default="")
    specs = models.JSONField(default=dict, blank=True)
    highlights = models.JSONField(default=list, blank=True)
    is_new = models.BooleanField(default=False, db_index=True)
    is_popular = models.BooleanField(default=False, db_index=True)
    is_bestseller = models.BooleanField(default=False, db_index=True)
    rating = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0.00"))
    review_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    wp_id = models.BigIntegerField(null=True, blank=True, unique=True, db_index=True)
    wp_status = models.CharField(max_length=32, blank=True, default="")
    wp_type = models.CharField(max_length=32, blank=True, default="")
    wp_tags = models.JSONField(default=list, blank=True)
    wp_attributes = models.JSONField(default=list, blank=True)
    wp_metadata = models.JSONField(default=dict, blank=True)
    wp_source_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-is_new", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(price__gte=0), name="product_price_gte_0"),
        ]
        indexes = [
            models.Index(fields=["price", "rating", "is_active"], name="prod_price_rating_active_idx"),
            models.Index(fields=["category", "is_active"], name="prod_cat_active_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.sku})"

    @property
    def discount_percent(self):
        if not self.previous_price or self.previous_price <= self.price:
            return 0
        return round(((self.previous_price - self.price) / self.previous_price) * 100)


class ProductImage(BaseUUIDModel):
    """Gallery image belonging to a Product."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="products/")
    alt_text = models.CharField(max_length=255, blank=True, default="")
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)
    wp_image_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    wp_source_url = models.URLField(max_length=500, blank=True, default="")
    wp_source_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["sort_order", "created_at"]
        indexes = [
            models.Index(fields=["product", "sort_order"], name="prod_img_sort_idx"),
        ]

    def __str__(self):
        return f"Image<{self.product.sku}:{self.sort_order}>"


class ProductVariant(BaseUUIDModel):
    """Optional configuration variant for a Product (e.g., RAM/storage/color)."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="variants",
    )
    variant_name = models.CharField(max_length=150)
    sku = models.CharField(max_length=64, unique=True)
    attributes = models.JSONField(default=dict, blank=True)
    price_override = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["variant_name"]
        indexes = [
            models.Index(fields=["product", "is_active"], name="prod_var_active_idx"),
        ]

    def __str__(self):
        return f"{self.product.sku} - {self.variant_name}"

    @property
    def effective_price(self):
        return self.price_override if self.price_override is not None else self.product.price
