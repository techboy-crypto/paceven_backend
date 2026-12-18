from django.urls import path

from inventory.views import (
    AdminInventoryRetrieveUpdateAPIView,
    ProductAvailabilityRetrieveAPIView,
)

app_name = "inventory"

urlpatterns = [
    path(
        "products/<slug:slug>/availability/",
        ProductAvailabilityRetrieveAPIView.as_view(),
        name="product-availability",
    ),
    path(
        "admin/inventory/<uuid:id>/",
        AdminInventoryRetrieveUpdateAPIView.as_view(),
        name="admin-inventory-detail",
    ),
]
