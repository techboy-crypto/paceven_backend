from django.db.models import Case, F, FloatField, Q, Value, When
from django.db.models.functions import Cast
import django_filters

from catalog.models import Product


def _extract_multi_tokens(query_dict, name, fallback_value):
    """Support both comma-separated (?brand=Dell,HP) and repeated (?brand=Dell&brand=HP) params."""
    raw_items = query_dict.getlist(name) if hasattr(query_dict, "getlist") else [fallback_value]
    tokens = []
    for item in raw_items:
        if not item:
            continue
        for part in str(item).split(","):
            cleaned = part.strip()
            if cleaned:
                tokens.append(cleaned)
    return tokens


def apply_keyword_search(queryset, keyword):
    """Filter products across name, brand, model number, SKU, and category names."""
    q = (keyword or "").strip()
    if not q:
        return queryset
    return queryset.filter(
        Q(name__icontains=q)
        | Q(brand__name__icontains=q)
        | Q(model_number__icontains=q)
        | Q(sku__icontains=q)
        | Q(category__name__icontains=q)
        | Q(subcategory__name__icontains=q)
    )


def apply_product_ordering(queryset, ordering_param):
    """Apply frontend-compatible product sorting without breaking queryset chaining."""
    key = (ordering_param or "newest").strip().lower()

    if key in ("price", "price_asc", "price-asc"):
        return queryset.order_by("price", "name")
    if key in ("-price", "price_desc", "price-desc"):
        return queryset.order_by("-price", "name")
    if key in ("rating", "-rating"):
        return queryset.order_by("-rating", "-review_count", "name")
    if key in ("discount", "-discount"):
        return queryset.annotate(
            discount_ratio=Case(
                When(
                    previous_price__isnull=False,
                    previous_price__gt=F("price"),
                    then=(
                        Cast(F("previous_price") - F("price"), FloatField())
                        / Cast(F("previous_price"), FloatField())
                    ),
                ),
                default=Value(0.0),
                output_field=FloatField(),
            )
        ).order_by("-discount_ratio", "-is_new", "name")

    return queryset.order_by("-is_new", "-created_at", "name")


class ProductFilterSet(django_filters.FilterSet):
    """FilterSet powering /products/ and /products/facets/."""

    q = django_filters.CharFilter(method="filter_keyword")
    search = django_filters.CharFilter(method="filter_keyword")
    category = django_filters.CharFilter(method="filter_category")
    subcategory = django_filters.CharFilter(method="filter_subcategory")
    brand = django_filters.CharFilter(method="filter_brand")
    min_price = django_filters.NumberFilter(field_name="price", lookup_expr="gte")
    max_price = django_filters.NumberFilter(field_name="price", lookup_expr="lte")
    min_rating = django_filters.NumberFilter(field_name="rating", lookup_expr="gte")
    in_stock = django_filters.BooleanFilter(method="filter_in_stock")
    on_sale = django_filters.BooleanFilter(method="filter_on_sale")
    is_new = django_filters.BooleanFilter(field_name="is_new")
    is_popular = django_filters.BooleanFilter(field_name="is_popular")
    is_bestseller = django_filters.BooleanFilter(field_name="is_bestseller")

    class Meta:
        model = Product
        fields = [
            "q",
            "search",
            "category",
            "subcategory",
            "brand",
            "min_price",
            "max_price",
            "min_rating",
            "in_stock",
            "on_sale",
            "is_new",
            "is_popular",
            "is_bestseller",
        ]

    def filter_keyword(self, queryset, name, value):
        return apply_keyword_search(queryset, value)

    def filter_category(self, queryset, name, value):
        tokens = [t.lower() for t in _extract_multi_tokens(self.data, name, value) if t.lower() != "all"]
        if not tokens:
            return queryset
        return queryset.filter(
            Q(category__slug__in=tokens)
            | Q(subcategory__slug__in=tokens)
            | Q(leaf_category__slug__in=tokens)
        )

    def filter_subcategory(self, queryset, name, value):
        tokens = _extract_multi_tokens(self.data, name, value)
        if not tokens:
            return queryset
        condition = Q()
        for token in tokens:
            condition |= Q(subcategory__slug__iexact=token) | Q(subcategory__name__iexact=token)
        return queryset.filter(condition)

    def filter_brand(self, queryset, name, value):
        tokens = _extract_multi_tokens(self.data, name, value)
        if not tokens:
            return queryset
        condition = Q()
        for token in tokens:
            condition |= Q(brand__slug__iexact=token) | Q(brand__name__iexact=token)
        return queryset.filter(condition)

    def filter_in_stock(self, queryset, name, value):
        if value is True:
            return queryset.filter(
                inventory__isnull=False,
                inventory__quantity_on_hand__gt=F("inventory__reserved_quantity"),
            )
        if value is False:
            return queryset.filter(
                Q(inventory__isnull=True)
                | Q(inventory__quantity_on_hand__lte=F("inventory__reserved_quantity"))
            )
        return queryset

    def filter_on_sale(self, queryset, name, value):
        if value is True:
            return queryset.filter(previous_price__isnull=False, previous_price__gt=F("price"))
        if value is False:
            return queryset.filter(Q(previous_price__isnull=True) | Q(previous_price__lte=F("price")))
        return queryset
