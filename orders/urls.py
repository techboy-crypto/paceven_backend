from django.urls import include, path
from rest_framework.routers import DefaultRouter

from orders.views import (
    AdminOrderViewSet,
    OrderCancelAPIView,
    OrderDetailRetrieveAPIView,
    OrderListCreateAPIView,
    ShippingMethodListAPIView,
)

app_name = "orders"

admin_router = DefaultRouter()
admin_router.register("admin/orders", AdminOrderViewSet, basename="admin-order")

urlpatterns = [
    path("shipping-methods/", ShippingMethodListAPIView.as_view(), name="shipping-methods"),
    path("orders/", OrderListCreateAPIView.as_view(), name="order-list-create"),
    path("orders/<str:order_number>/", OrderDetailRetrieveAPIView.as_view(), name="order-detail"),
    path("orders/<str:order_number>/cancel/", OrderCancelAPIView.as_view(), name="order-cancel"),
    path("", include(admin_router.urls)),
]
