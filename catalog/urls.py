from django.urls import include, path
from rest_framework.routers import DefaultRouter

from catalog.views import (
    AdminBrandViewSet,
    AdminCategoryViewSet,
    AdminProductViewSet,
    BrandListAPIView,
    CategoryDetailRetrieveAPIView,
    CategoryTreeListAPIView,
    ProductCompareListAPIView,
    ProductDetailRetrieveAPIView,
    ProductFacetsAPIView,
    ProductListAPIView,
    RelatedProductsListAPIView,
    SearchAutocompleteAPIView,
    ShortcutCategoryListAPIView,
)

app_name = "catalog"

admin_router = DefaultRouter()
admin_router.register("admin/categories", AdminCategoryViewSet, basename="admin-category")
admin_router.register("admin/brands", AdminBrandViewSet, basename="admin-brand")
admin_router.register("admin/products", AdminProductViewSet, basename="admin-product")

urlpatterns = [
    path("categories/", CategoryTreeListAPIView.as_view(), name="category-tree"),
    path("categories/shortcuts/", ShortcutCategoryListAPIView.as_view(), name="category-shortcuts"),
    path("categories/<slug:slug>/", CategoryDetailRetrieveAPIView.as_view(), name="category-detail"),
    path("brands/", BrandListAPIView.as_view(), name="brand-list"),
    path("search/autocomplete/", SearchAutocompleteAPIView.as_view(), name="search-autocomplete"),
    path("products/", ProductListAPIView.as_view(), name="product-list"),
    path("products/facets/", ProductFacetsAPIView.as_view(), name="product-facets"),
    path("products/compare/", ProductCompareListAPIView.as_view(), name="product-compare"),
    path("products/<slug:slug>/", ProductDetailRetrieveAPIView.as_view(), name="product-detail"),
    path("products/<slug:slug>/related/", RelatedProductsListAPIView.as_view(), name="product-related"),
    path("", include(admin_router.urls)),
]
