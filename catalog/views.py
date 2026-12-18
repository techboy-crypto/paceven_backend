import uuid
from django.db.models import Case, Count, F, IntegerField, Max, Min, Prefetch, Q, Value, When
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters as drf_filters, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny, IsAdminUser

from catalog.filters import ProductFilterSet, _extract_multi_tokens, apply_keyword_search, apply_product_ordering
from catalog.models import Brand, Category, Product, ProductImage, ProductVariant
from catalog.serializers import (
    AdminBrandSerializer,
    AdminCategorySerializer,
    AdminProductSerializer,
    AutocompleteProductSerializer,
    BrandSerializer,
    CategoryDetailSerializer,
    CategoryTreeSerializer,
    ProductCompareSerializer,
    ProductDetailSerializer,
    ProductSummarySerializer,
    ShortcutCategorySerializer,
)
from core.mixins import APIResponseModelViewSetMixin
from core.pagination import StandardPagination
from core.responses import APIResponse


def _product_list_queryset():
    """Shared optimized queryset for paginated/list product views."""
    return (
        Product.objects.filter(is_active=True)
        .select_related("category", "subcategory", "leaf_category", "brand", "inventory")
        .prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("sort_order", "created_at"))
        )
    )


def _product_detail_queryset():
    """Shared optimized queryset eliminating N+1 queries on PDP detail reads."""
    return _product_list_queryset().prefetch_related(
        Prefetch(
            "variants",
            queryset=ProductVariant.objects.filter(is_active=True)
            .select_related("inventory")
            .order_by("variant_name"),
        ),
    )


class CatalogPagination(StandardPagination):
    """Standard pagination with catalog-specific message."""

    message = "Products retrieved successfully"


class CategoryTreeListAPIView(ListAPIView):
    """Return the active 3-level category tree for MegaMenu, Header, and Sidebar."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = CategoryTreeSerializer
    pagination_class = None

    def get_queryset(self):
        active_ordered = Category.objects.filter(is_active=True).order_by("sort_order", "name")
        return (
            Category.objects.filter(parent__isnull=True, is_active=True)
            .order_by("sort_order", "name")
            .prefetch_related(
                Prefetch("children", queryset=active_ordered),
                Prefetch("children__children", queryset=active_ordered),
            )
        )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Categories retrieved successfully",
        )


class ShortcutCategoryListAPIView(ListAPIView):
    """Return homepage CategoryStrip shortcut cards."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ShortcutCategorySerializer
    pagination_class = None

    def get_queryset(self):
        return Category.objects.filter(
            is_active=True,
            is_shortcut=True,
        ).order_by("shortcut_sort_order", "sort_order", "name")

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Shortcut categories retrieved successfully",
        )


class CategoryDetailRetrieveAPIView(RetrieveAPIView):
    """Return category details, ancestor breadcrumbs, and direct child categories."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = CategoryDetailSerializer
    lookup_field = "slug"

    def get_queryset(self):
        active_children = Category.objects.filter(is_active=True).order_by("sort_order", "name")
        return (
            Category.objects.filter(is_active=True)
            .select_related("parent", "parent__parent")
            .prefetch_related(Prefetch("children", queryset=active_children))
        )

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return APIResponse.success(
            data=serializer.data,
            message="Category retrieved successfully",
        )


class BrandListAPIView(ListAPIView):
    """Return active manufacturer brands for /info/brands and catalog filters."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BrandSerializer
    pagination_class = None

    def get_queryset(self):
        queryset = Brand.objects.filter(is_active=True).order_by("name")
        search = self.request.query_params.get("search", "").strip()
        if search:
            queryset = queryset.filter(name__icontains=search)
        return queryset

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Brands retrieved successfully",
        )


class ProductListAPIView(ListAPIView):
    """Paginated product catalog supporting search, multi-facet filters, and sorting."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductSummarySerializer
    pagination_class = CatalogPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = ProductFilterSet

    def get_queryset(self):
        queryset = _product_list_queryset()
        ordering = self.request.query_params.get("ordering", "newest")
        return apply_product_ordering(queryset, ordering)


class ProductFacetsAPIView(GenericAPIView):
    """Return dynamic filter facet counts and price bounds for the active catalog scope."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductSummarySerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = ProductFilterSet

    def get_queryset(self):
        return Product.objects.filter(is_active=True)

    def get(self, request, *args, **kwargs):
        scoped_qs = self.filter_queryset(self.get_queryset())

        aggregates = scoped_qs.aggregate(
            min_price=Min("price"),
            max_price=Max("price"),
            total_count=Count("id"),
            on_sale_count=Count(
                "id",
                filter=Q(previous_price__isnull=False, previous_price__gt=F("price")),
            ),
            in_stock_count=Count(
                "id",
                filter=Q(
                    inventory__isnull=False,
                    inventory__quantity_on_hand__gt=F("inventory__reserved_quantity"),
                ),
            ),
        )

        brand_rows = (
            scoped_qs.values("brand__name", "brand__slug")
            .annotate(count=Count("id"))
            .order_by("brand__name")
        )
        brands = [
            {
                "name": row["brand__name"],
                "slug": row["brand__slug"],
                "count": row["count"],
            }
            for row in brand_rows
            if row["brand__name"]
        ]

        subcat_rows = (
            scoped_qs.filter(subcategory__isnull=False)
            .values("subcategory__name", "subcategory__slug")
            .annotate(count=Count("id"))
            .order_by("subcategory__name")
        )
        subcategories = [
            {
                "name": row["subcategory__name"],
                "slug": row["subcategory__slug"],
                "count": row["count"],
            }
            for row in subcat_rows
        ]

        return APIResponse.success(
            data={
                "total_count": aggregates["total_count"] or 0,
                "min_price": aggregates["min_price"] or 0,
                "max_price": aggregates["max_price"] or 0,
                "on_sale_count": aggregates["on_sale_count"] or 0,
                "in_stock_count": aggregates["in_stock_count"] or 0,
                "brands": brands,
                "subcategories": subcategories,
            },
            message="Product facets retrieved successfully",
        )


class SearchAutocompleteAPIView(GenericAPIView):
    """Return instant matching categories and top product hits for header SearchBar."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = AutocompleteProductSerializer

    def get(self, request, *args, **kwargs):
        query = (
            request.query_params.get("q")
            or request.query_params.get("search")
            or ""
        ).strip()

        if not query:
            return APIResponse.success(
                data={"categories": [], "products": [], "total": 0},
                message="Autocomplete suggestions retrieved successfully",
            )

        matching_cats = (
            Category.objects.filter(is_active=True, name__icontains=query)
            .select_related("parent", "parent__parent")
            .annotate(
                cat_rank=Case(
                    When(name__iexact=query, then=Value(0)),
                    When(parent__isnull=True, then=Value(1)),
                    When(parent__parent__isnull=True, then=Value(2)),
                    default=Value(3),
                    output_field=IntegerField(),
                )
            )
            .order_by("cat_rank", "sort_order", "name")[:4]
        )

        categories = []
        for cat in matching_cats:
            parent_parts = []
            if cat.parent and cat.parent.parent:
                parent_parts.append(cat.parent.parent.name)
            if cat.parent:
                parent_parts.append(cat.parent.name)
            categories.append(
                {
                    "id": str(cat.id),
                    "name": cat.name,
                    "slug": cat.slug,
                    "parent_name": " > ".join(parent_parts),
                }
            )

        product_qs = apply_keyword_search(_product_list_queryset(), query).order_by(
            "-is_bestseller", "-is_popular", "name"
        )
        total_products = product_qs.count()
        top_products = list(product_qs[:5])
        products_data = self.get_serializer(top_products, many=True).data

        return APIResponse.success(
            data={
                "categories": categories,
                "products": products_data,
                "total": total_products,
            },
            message="Autocomplete suggestions retrieved successfully",
        )


class ProductDetailRetrieveAPIView(RetrieveAPIView):
    """Return full Product Details & QuickView payload by slug."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductDetailSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return _product_detail_queryset()

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return APIResponse.success(
            data=serializer.data,
            message="Product retrieved successfully",
        )


class RelatedProductsListAPIView(ListAPIView):
    """Return up to 8 related products sharing category or brand."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductSummarySerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Product.objects.none()
        target = get_object_or_404(Product, slug=self.kwargs["slug"], is_active=True)
        return (
            _product_list_queryset()
            .exclude(pk=target.pk)
            .filter(Q(category_id=target.category_id) | Q(brand_id=target.brand_id))
            .annotate(
                relevance=Case(
                    When(subcategory_id=target.subcategory_id, then=Value(3)),
                    When(category_id=target.category_id, then=Value(2)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
            .order_by("-relevance", "-is_bestseller", "-rating", "name")[:8]
        )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Related products retrieved successfully",
        )


class ProductCompareListAPIView(ListAPIView):
    """Return normalized comparison matrix for up to 4 products by IDs or slugs."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductCompareSerializer
    pagination_class = None
    MAX_COMPARE = 4

    def get_queryset(self):
        id_tokens = _extract_multi_tokens(self.request.query_params, "ids", None)
        slug_tokens = _extract_multi_tokens(self.request.query_params, "slugs", None)

        if len(id_tokens) + len(slug_tokens) > self.MAX_COMPARE:
            raise ValidationError(
                {"ids": f"You can compare up to {self.MAX_COMPARE} products at a time."}
            )

        if not id_tokens and not slug_tokens:
            return Product.objects.none()

        parsed_ids = []
        for raw_id in id_tokens:
            try:
                parsed_ids.append(uuid.UUID(raw_id))
            except ValueError as exc:
                raise ValidationError({"ids": f"Invalid product UUID: {raw_id}"}) from exc

        condition = Q()
        if parsed_ids:
            condition |= Q(id__in=parsed_ids)
        if slug_tokens:
            condition |= Q(slug__in=slug_tokens)

        products = list(_product_list_queryset().filter(condition))
        order_map = {}
        for idx, pid in enumerate(parsed_ids):
            order_map[str(pid)] = idx
        base = len(parsed_ids)
        for idx, slug in enumerate(slug_tokens):
            order_map.setdefault(slug, base + idx)

        products.sort(
            key=lambda p: min(
                order_map.get(str(p.id), 999),
                order_map.get(p.slug, 999),
            )
        )
        return products

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return APIResponse.success(
            data=serializer.data,
            message="Comparison products retrieved successfully",
        )


class AdminCategoryViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for managing Categories and shortcuts."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminCategorySerializer
    pagination_class = StandardPagination
    resource_name = "Category"
    queryset = Category.objects.select_related("parent").order_by("sort_order", "name")


class AdminBrandViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for managing Brands."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminBrandSerializer
    pagination_class = StandardPagination
    resource_name = "Brand"
    queryset = Brand.objects.all().order_by("name")


class AdminProductViewSet(APIResponseModelViewSetMixin, viewsets.ModelViewSet):
    """Staff-only CRUD ViewSet for managing Products."""

    permission_classes = [IsAdminUser]
    serializer_class = AdminProductSerializer
    pagination_class = StandardPagination
    resource_name = "Product"
    filter_backends = [drf_filters.SearchFilter]
    search_fields = ["name", "sku", "model_number"]
    queryset = Product.objects.select_related(
        "category", "subcategory", "leaf_category", "brand", "inventory"
    ).order_by("-created_at")
