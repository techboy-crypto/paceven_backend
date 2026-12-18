from django.utils.text import slugify
from rest_framework import serializers

from catalog.models import Brand, Category, Product, ProductImage, ProductVariant
from core.utils import build_media_url
from inventory.models import Inventory


class LeafCategorySerializer(serializers.ModelSerializer):
    """Level-3 leaf category serializer."""

    class Meta:
        model = Category
        fields = ["id", "name", "slug"]


class SubCategorySerializer(serializers.ModelSerializer):
    """Level-2 subcategory serializer with level-3 leaf items."""

    items = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "items"]

    def get_items(self, obj):
        active_children = [c for c in obj.children.all() if c.is_active]
        return LeafCategorySerializer(active_children, many=True).data


class CategoryTreeSerializer(serializers.ModelSerializer):
    """Level-1 root category serializer matching MegaMenu / MobileMenuDrawer shape."""

    image = serializers.SerializerMethodField()
    subcategories = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description", "image", "subcategories"]

    def get_image(self, obj):
        return build_media_url(self.context.get("request"), obj.image)

    def get_subcategories(self, obj):
        active_children = [c for c in obj.children.all() if c.is_active]
        return SubCategorySerializer(active_children, many=True).data


class ShortcutCategorySerializer(serializers.ModelSerializer):
    """Homepage CategoryStrip shortcut card serializer."""

    label = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    gradient = serializers.CharField(source="gradient_css")

    class Meta:
        model = Category
        fields = ["id", "label", "slug", "image", "gradient"]

    def get_label(self, obj):
        return obj.shortcut_label or obj.name

    def get_image(self, obj):
        return build_media_url(self.context.get("request"), obj.image)


class CategoryDetailSerializer(serializers.ModelSerializer):
    """Single category detail payload with breadcrumb trail and direct children."""

    image = serializers.SerializerMethodField()
    breadcrumbs = serializers.SerializerMethodField()
    children = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "image",
            "breadcrumbs",
            "children",
        ]

    def get_image(self, obj):
        return build_media_url(self.context.get("request"), obj.image)

    def get_breadcrumbs(self, obj):
        return obj.get_breadcrumbs()

    def get_children(self, obj):
        active_children = [c for c in obj.children.all() if c.is_active]
        return LeafCategorySerializer(active_children, many=True).data


class BrandSerializer(serializers.ModelSerializer):
    """Public manufacturer brand directory serializer."""

    logo = serializers.SerializerMethodField()

    class Meta:
        model = Brand
        fields = ["id", "name", "slug", "logo"]

    def get_logo(self, obj):
        return build_media_url(self.context.get("request"), obj.logo)


def _get_inventory_snapshot(inventory_obj):
    """Extract stock status and available quantity safely from an Inventory object."""
    if not inventory_obj:
        return "out_of_stock", 0
    return inventory_obj.stock_status, inventory_obj.available_quantity


def _get_ordered_images(product):
    """Return prefetched product images ordered by primary flag and sort_order."""
    images = list(product.images.all())
    images.sort(key=lambda img: (not img.is_primary, img.sort_order))
    return images


class ProductImageSerializer(serializers.ModelSerializer):
    """Product gallery image serializer."""

    image = serializers.SerializerMethodField()

    class Meta:
        model = ProductImage
        fields = ["id", "image", "alt_text", "is_primary", "sort_order"]

    def get_image(self, obj):
        return build_media_url(self.context.get("request"), obj.image)


class ProductVariantSerializer(serializers.ModelSerializer):
    """Active product variant serializer with inventory status."""

    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    stock_status = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "variant_name",
            "sku",
            "attributes",
            "price_override",
            "effective_price",
            "stock_status",
            "available_quantity",
        ]

    def get_stock_status(self, obj):
        inv = getattr(obj, "inventory", None)
        return _get_inventory_snapshot(inv)[0]

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return _get_inventory_snapshot(inv)[1]


class ProductSummarySerializer(serializers.ModelSerializer):
    """Catalog card & related-carousel product summary serializer."""

    brand = serializers.CharField(source="brand.name", read_only=True)
    brand_slug = serializers.CharField(source="brand.slug", read_only=True)
    category = serializers.CharField(source="category.slug", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    subcategory = serializers.SerializerMethodField()
    subcategory_name = serializers.SerializerMethodField()
    leaf_category = serializers.SerializerMethodField()
    discount_percent = serializers.IntegerField(read_only=True)
    stock_status = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "slug",
            "name",
            "brand",
            "brand_slug",
            "model_number",
            "sku",
            "category",
            "category_name",
            "subcategory",
            "subcategory_name",
            "leaf_category",
            "price",
            "previous_price",
            "discount_percent",
            "is_new",
            "is_popular",
            "is_bestseller",
            "rating",
            "review_count",
            "stock_status",
            "available_quantity",
            "image",
            "short_description",
            "specs",
        ]

    def get_subcategory(self, obj):
        return obj.subcategory.slug if obj.subcategory_id else None

    def get_subcategory_name(self, obj):
        return obj.subcategory.name if obj.subcategory_id else None

    def get_leaf_category(self, obj):
        return obj.leaf_category.slug if obj.leaf_category_id else None

    def get_stock_status(self, obj):
        inv = getattr(obj, "inventory", None)
        return _get_inventory_snapshot(inv)[0]

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return _get_inventory_snapshot(inv)[1]

    def get_image(self, obj):
        images = _get_ordered_images(obj)
        if not images:
            return None
        return build_media_url(self.context.get("request"), images[0].image)


class ProductCompareSerializer(ProductSummarySerializer):
    """Normalized product comparison payload for up to 4 products."""

    compare_specs = serializers.SerializerMethodField()

    class Meta(ProductSummarySerializer.Meta):
        fields = [
            *ProductSummarySerializer.Meta.fields,
            "compare_specs",
        ]

    def get_compare_specs(self, obj):
        specs = obj.specs or {}
        return {
            "brand": obj.brand.name,
            "model_number": obj.model_number,
            "sku": obj.sku,
            "category": f"{obj.category.name} / {obj.subcategory.name}" if obj.subcategory_id else obj.category.name,
            "processor": specs.get("Processor") or specs.get("Chip") or "—",
            "memory": specs.get("Memory") or "—",
            "storage": specs.get("Storage") or "—",
            "display": specs.get("Display") or "—",
            "graphics": specs.get("Graphics") or specs.get("Resolution") or specs.get("Ports") or "—",
            "stock_status": self.get_stock_status(obj),
        }


class ProductDetailSerializer(ProductSummarySerializer):
    """Full Product Details & QuickView serializer."""

    gallery = serializers.SerializerMethodField()
    images = ProductImageSerializer(many=True, read_only=True)
    variants = ProductVariantSerializer(many=True, read_only=True)
    breadcrumbs = serializers.SerializerMethodField()

    class Meta(ProductSummarySerializer.Meta):
        fields = [
            *ProductSummarySerializer.Meta.fields,
            "full_description",
            "highlights",
            "gallery",
            "images",
            "variants",
            "breadcrumbs",
        ]

    def get_gallery(self, obj):
        request = self.context.get("request")
        return [
            build_media_url(request, img.image)
            for img in _get_ordered_images(obj)
        ]

    def get_breadcrumbs(self, obj):
        trail = [{"id": str(obj.category.id), "name": obj.category.name, "slug": obj.category.slug}]
        if obj.subcategory_id:
            trail.append(
                {
                    "id": str(obj.subcategory.id),
                    "name": obj.subcategory.name,
                    "slug": obj.subcategory.slug,
                }
            )
        if obj.leaf_category_id and obj.leaf_category_id != obj.subcategory_id:
            trail.append(
                {
                    "id": str(obj.leaf_category.id),
                    "name": obj.leaf_category.name,
                    "slug": obj.leaf_category.slug,
                }
            )
        return trail


class AutocompleteProductSerializer(serializers.ModelSerializer):
    """Lightweight product hit serializer for header SearchBar autocomplete."""

    brand = serializers.CharField(source="brand.name", read_only=True)
    image = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "slug",
            "name",
            "brand",
            "model_number",
            "sku",
            "price",
            "previous_price",
            "image",
        ]

    def get_image(self, obj):
        images = _get_ordered_images(obj)
        if not images:
            return None
        return build_media_url(self.context.get("request"), images[0].image)


class ProductCompareSerializer(ProductSummarySerializer):
    """Normalized product comparison payload for up to 4 products."""

    compare_specs = serializers.SerializerMethodField()

    class Meta(ProductSummarySerializer.Meta):
        fields = [
            *ProductSummarySerializer.Meta.fields,
            "compare_specs",
        ]

    def get_compare_specs(self, obj):
        specs = obj.specs or {}
        return {
            "brand": obj.brand.name,
            "model_number": obj.model_number,
            "sku": obj.sku,
            "category": f"{obj.category.name} / {obj.subcategory.name}" if obj.subcategory_id else obj.category.name,
            "processor": specs.get("Processor") or specs.get("Chip") or "—",
            "memory": specs.get("Memory") or "—",
            "storage": specs.get("Storage") or "—",
            "display": specs.get("Display") or "—",
            "graphics": specs.get("Graphics") or specs.get("Resolution") or specs.get("Ports") or "—",
            "stock_status": self.get_stock_status(obj),
        }


class AdminCategorySerializer(serializers.ModelSerializer):
    """Admin CRUD serializer for 3-level Category tree and shortcuts."""

    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = Category
        fields = [
            "id",
            "parent",
            "name",
            "slug",
            "description",
            "image",
            "gradient_css",
            "is_shortcut",
            "shortcut_label",
            "shortcut_sort_order",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            attrs["slug"] = slugify(attrs["name"])
        return attrs


class AdminBrandSerializer(serializers.ModelSerializer):
    """Admin CRUD serializer for Brand management."""

    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = Brand
        fields = ["id", "name", "slug", "logo", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            attrs["slug"] = slugify(attrs["name"])
        return attrs


class AdminProductSerializer(serializers.ModelSerializer):
    """Admin CRUD serializer for Product creation, updates, and stock linkage."""

    slug = serializers.SlugField(required=False, allow_blank=True)
    initial_stock = serializers.IntegerField(min_value=0, required=False, write_only=True)
    inventory_id = serializers.UUIDField(source="inventory.id", read_only=True, default=None)
    stock_status = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "category",
            "subcategory",
            "leaf_category",
            "brand",
            "name",
            "slug",
            "sku",
            "model_number",
            "price",
            "previous_price",
            "short_description",
            "full_description",
            "specs",
            "highlights",
            "is_new",
            "is_popular",
            "is_bestseller",
            "rating",
            "review_count",
            "is_active",
            "initial_stock",
            "inventory_id",
            "stock_status",
            "available_quantity",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "rating", "review_count", "created_at", "updated_at"]

    def get_stock_status(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.stock_status if inv else "out_of_stock"

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.available_quantity if inv else 0

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            attrs["slug"] = slugify(attrs["name"])
        return attrs

    def create(self, validated_data):
        initial_stock = validated_data.pop("initial_stock", 0)
        product = super().create(validated_data)
        Inventory.objects.get_or_create(
            product=product,
            defaults={"quantity_on_hand": initial_stock},
        )
        return product

