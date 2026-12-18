from decimal import Decimal
import hashlib
import hmac
import json
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.management import call_command
from django.http import Http404
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import (
    AuthenticationFailed,
    NotAuthenticated,
    PermissionDenied,
    ValidationError,
)
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory, APITestCase

from catalog.models import Brand, Category, Product
from content.models import BlogCategory, CallbackRequest, ContactInquiry
from core.exceptions import custom_exception_handler
from core.models import BaseUUIDModel
from core.pagination import StandardPagination
from core.responses import APIResponse
from inventory.models import Inventory
from orders.models import Order
from reviews.models import Review

User = get_user_model()


class APIResponseTests(SimpleTestCase):
    """Verify standardized APIResponse envelope shapes."""

    def test_success_envelope(self):
        response = APIResponse.success(
            data={"key": "value"},
            message="Loaded",
            status_code=status.HTTP_201_CREATED,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data,
            {
                "success": True,
                "message": "Loaded",
                "data": {"key": "value"},
                "errors": None,
            },
        )

    def test_error_envelope(self):
        response = APIResponse.error(
            message="Validation failed",
            errors={"email": ["Invalid email"]},
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data,
            {
                "success": False,
                "message": "Validation failed",
                "data": None,
                "errors": {"email": ["Invalid email"]},
            },
        )


class CustomExceptionHandlerTests(SimpleTestCase):
    """Verify consistent error envelopes across DRF and unhandled exceptions."""

    def setUp(self):
        self.factory = APIRequestFactory()

    def test_validation_error(self):
        exc = ValidationError({"email": ["Enter a valid email address."]})
        response = custom_exception_handler(exc, {"request": self.factory.get("/")})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.data["success"])
        self.assertEqual(response.data["message"], "Validation failed")
        self.assertIn("email", response.data["errors"])

    def test_authentication_errors(self):
        for exc in (NotAuthenticated(), AuthenticationFailed("Invalid token")):
            response = custom_exception_handler(exc, {"request": self.factory.get("/")})
            self.assertEqual(response.status_code, 401)
            self.assertFalse(response.data["success"])
            self.assertIsNone(response.data["data"])

    def test_permission_denied(self):
        for exc in (PermissionDenied(), DjangoPermissionDenied()):
            response = custom_exception_handler(exc, {"request": self.factory.get("/")})
            self.assertEqual(response.status_code, 403)
            self.assertFalse(response.data["success"])

    def test_not_found(self):
        response = custom_exception_handler(Http404(), {"request": self.factory.get("/")})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.data["success"])

    def test_unhandled_server_error_sanitized(self):
        with patch("core.exceptions.logger.exception") as mock_log:
            response = custom_exception_handler(
                RuntimeError("sensitive db detail"),
                {"request": self.factory.get("/")},
            )
        mock_log.assert_called_once()
        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.data["success"])
        self.assertEqual(response.data["errors"], {"detail": "Internal server error"})


class StandardPaginationTests(SimpleTestCase):
    """Verify StandardPagination returns items + pagination inside APIResponse."""

    def test_paginated_response_envelope(self):
        factory = APIRequestFactory()
        drf_request = Request(factory.get("/api/v1/items/?page=2&page_size=5"))
        paginator = StandardPagination()
        queryset = list(range(1, 13))
        page = paginator.paginate_queryset(queryset, drf_request)
        response = paginator.get_paginated_response(page)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["success"])
        self.assertIsNone(response.data["errors"])
        self.assertEqual(response.data["data"]["items"], [6, 7, 8, 9, 10])
        pagination = response.data["data"]["pagination"]
        self.assertEqual(pagination["count"], 12)
        self.assertEqual(pagination["page"], 2)
        self.assertEqual(pagination["page_size"], 5)
        self.assertEqual(pagination["total_pages"], 3)
        self.assertIsNotNone(pagination["next"])
        self.assertIsNotNone(pagination["previous"])


class BaseUUIDModelTests(SimpleTestCase):
    """Verify BaseUUIDModel fields and abstract configuration."""

    def test_abstract_fields(self):
        self.assertTrue(BaseUUIDModel._meta.abstract)
        field_names = {f.name for f in BaseUUIDModel._meta.fields}
        self.assertEqual(field_names, {"id", "created_at", "updated_at"})
        self.assertTrue(BaseUUIDModel._meta.get_field("id").primary_key)


class HealthCheckAPITests(SimpleTestCase):
    """Verify GET /api/v1/health/ endpoint behavior."""

    databases = {"default"}

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("core:health-check")

    def test_health_check_success(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "success": True,
                "message": "Service is healthy",
                "data": {"status": "healthy", "database": "connected"},
                "errors": None,
            },
        )

    def test_health_check_database_failure(self):
        with patch("core.views.connection.cursor", side_effect=RuntimeError("DB down")):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {
                "success": False,
                "message": "Database connection failed.",
                "data": None,
                "errors": {"database": "unavailable"},
            },
        )


class AdminPhase12APITests(APITestCase):
    """Verify staff-only /api/v1/admin/* CRUD, role isolation, OpenAPI docs, and E2E flow."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")
        call_command("seed_phase8")
        call_command("seed_phase10")
        call_command("seed_phase11", "--images-dir", "__nonexistent__")

    def setUp(self):
        self.customer = User.objects.create_user(
            email="regular@example.com",
            password="StrongPassword!2026",
            first_name="Regular",
            last_name="Shopper",
        )
        self.admin = User.objects.create_superuser(
            email="admin@dukatech.co.ke",
            password="AdminPassword!2026",
            first_name="Store",
            last_name="Admin",
        )

    def test_non_staff_receives_403_and_unauth_receives_401_on_admin_endpoints(self):
        admin_get_routes = [
            reverse("core:admin-dashboard-summary"),
            reverse("catalog:admin-category-list"),
            reverse("catalog:admin-brand-list"),
            reverse("catalog:admin-product-list"),
            reverse("orders:admin-order-list"),
            reverse("promotions:admin-coupon-list"),
            reverse("promotions:admin-banner-list"),
            reverse("content:admin-blog-list"),
            reverse("content:admin-inquiry-list"),
            reverse("content:admin-callback-list"),
            reverse("reviews:admin-review-list"),
        ]
        for url in admin_get_routes:
            self.client.force_authenticate(user=None)
            self.assertEqual(
                self.client.get(url).status_code,
                status.HTTP_401_UNAUTHORIZED,
                f"Expected 401 unauth for {url}",
            )
            self.client.force_authenticate(user=self.customer)
            self.assertEqual(
                self.client.get(url).status_code,
                status.HTTP_403_FORBIDDEN,
                f"Expected 403 non-staff for {url}",
            )

        inv = Inventory.objects.first()
        self.client.force_authenticate(user=self.customer)
        self.assertEqual(
            self.client.patch(
                reverse("inventory:admin-inventory-detail", kwargs={"id": inv.id}),
                {"quantity_on_hand": 99},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_admin_crud_inventory_moderation_and_openapi_endpoints(self):
        self.client.force_authenticate(user=self.admin)

        # OpenAPI schema & Swagger UI endpoints respond 200
        self.assertEqual(self.client.get(reverse("api-schema")).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(reverse("api-docs")).status_code, status.HTTP_200_OK)

        # #53 Category & #54 Brand & #55 Product CRUD (with auto inventory)
        cat_res = self.client.post(
            reverse("catalog:admin-category-list"),
            {"name": "Smart Wearables"},
            format="json",
        )
        self.assertEqual(cat_res.status_code, status.HTTP_201_CREATED)
        cat_id = cat_res.json()["data"]["id"]

        brand_res = self.client.post(
            reverse("catalog:admin-brand-list"),
            {"name": "Garmin"},
            format="json",
        )
        self.assertEqual(brand_res.status_code, status.HTTP_201_CREATED)
        brand_id = brand_res.json()["data"]["id"]

        prod_res = self.client.post(
            reverse("catalog:admin-product-list"),
            {
                "category": cat_id,
                "brand": brand_id,
                "name": "Garmin Fenix 8 Watch",
                "sku": "GAR-FENIX-8",
                "price": "115000.00",
                "initial_stock": 2,
            },
            format="json",
        )
        self.assertEqual(prod_res.status_code, status.HTTP_201_CREATED)
        prod_data = prod_res.json()["data"]
        self.assertEqual(prod_data["stock_status"], Inventory.StockStatus.LOW_STOCK)

        # #56 Inventory adjust updates stock status
        inv_res = self.client.patch(
            reverse("inventory:admin-inventory-detail", kwargs={"id": prod_data["inventory_id"]}),
            {"quantity_on_hand": 25},
            format="json",
        )
        self.assertEqual(inv_res.status_code, status.HTTP_200_OK)
        self.assertEqual(inv_res.json()["data"]["stock_status"], Inventory.StockStatus.IN_STOCK)

        # #58 Coupon & #59 Banner CRUD
        coupon_res = self.client.post(
            reverse("promotions:admin-coupon-list"),
            {"code": "ADMIN20", "discount_type": "percent", "value": "20.00", "label": "VIP 20%"},
            format="json",
        )
        self.assertEqual(coupon_res.status_code, status.HTTP_201_CREATED)

        banner_res = self.client.post(
            reverse("promotions:admin-banner-list"),
            {"placement": "bento", "title": "Admin Promo", "cta_url": "/products"},
            format="json",
        )
        self.assertEqual(banner_res.status_code, status.HTTP_201_CREATED)

        # #60 Blog post CRUD
        blog_cat = BlogCategory.objects.first()
        blog_res = self.client.post(
            reverse("content:admin-blog-list"),
            {
                "category": str(blog_cat.id),
                "title": "Admin Hardware News",
                "excerpt": "Latest enterprise release.",
            },
            format="json",
        )
        self.assertEqual(blog_res.status_code, status.HTTP_201_CREATED)

        # #61 Inquiries, Callbacks & Reviews moderation
        inquiry = ContactInquiry.objects.create(
            name="Lead User", email="lead@example.com", subject="Quote", message="Need 5 units."
        )
        inq_res = self.client.patch(
            reverse("content:admin-inquiry-update", kwargs={"id": inquiry.id}),
            {"status": ContactInquiry.Status.RESOLVED},
            format="json",
        )
        self.assertEqual(inq_res.json()["data"]["status"], ContactInquiry.Status.RESOLVED)

        cb = CallbackRequest.objects.create(name="Call User", phone="+254700000999", topic="Quote")
        cb_res = self.client.patch(
            reverse("content:admin-callback-update", kwargs={"id": cb.id}),
            {"status": CallbackRequest.Status.CALLED},
            format="json",
        )
        self.assertEqual(cb_res.json()["data"]["status"], CallbackRequest.Status.CALLED)

        product = Product.objects.get(pk=prod_data["id"])
        review = Review.objects.create(
            product=product, user=self.customer, author_name="Regular", rating=5, comment="Awesome!"
        )
        mod_res = self.client.patch(
            reverse("reviews:admin-review-moderate", kwargs={"id": review.id}),
            {"is_approved": False},
            format="json",
        )
        self.assertFalse(mod_res.json()["data"]["is_approved"])
        product.refresh_from_db()
        self.assertEqual(product.review_count, 0)

    def test_end_to_end_guest_to_order_payment_and_admin_dashboard_summary(self):
        product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")

        # 1. Guest adds to cart and applies DUKA10 coupon
        guest_add = self.client.post(
            reverse("cart:cart-item-add"),
            {"product_id": str(product.id), "quantity": 1},
            format="json",
        )
        session_token = guest_add.headers["X-Cart-Session"]
        self.client.post(
            reverse("cart:cart-apply-coupon"),
            {"code": "DUKA10"},
            format="json",
            HTTP_X_CART_SESSION=session_token,
        )

        # 2. Customer logs in & merges guest cart
        self.client.force_authenticate(user=self.customer)
        merge_res = self.client.post(
            reverse("cart:cart-merge"),
            {},
            format="json",
            HTTP_X_CART_SESSION=session_token,
        )
        self.assertEqual(merge_res.status_code, status.HTTP_200_OK)
        self.assertEqual(merge_res.json()["data"]["coupon"]["code"], "DUKA10")

        # 3. Customer places order
        order_res = self.client.post(
            reverse("orders:order-list-create"),
            {
                "shipping_method": "standard",
                "first_name": "Regular",
                "last_name": "Shopper",
                "email": "regular@example.com",
                "phone": "+254712345678",
                "street": "Westlands",
                "city": "Nairobi",
            },
            format="json",
        )
        self.assertEqual(order_res.status_code, status.HTTP_201_CREATED)
        order_data = order_res.json()["data"]

        # 4. Customer initiates M-Pesa payment and signed webhook confirms payment
        pay_res = self.client.post(
            reverse("payments:payment-initiate"),
            {"order_number": order_data["order_number"], "provider": "mpesa"},
            format="json",
        )
        tx_id = pay_res.json()["data"]["transaction_id"]

        self.client.force_authenticate(user=None)
        body_bytes = json.dumps({"transaction_id": tx_id, "status": "succeeded"}).encode("utf-8")
        sig = hmac.new(
            settings.PAYMENT_WEBHOOK_SECRET.encode("utf-8"), body_bytes, hashlib.sha256
        ).hexdigest()
        webhook_res = self.client.post(
            reverse("payments:payment-webhook", kwargs={"provider": "mpesa"}),
            data=body_bytes,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=sig,
        )
        self.assertEqual(webhook_res.status_code, status.HTTP_200_OK)

        # 5. Admin transitions order to shipped and checks dashboard KPIs
        self.client.force_authenticate(user=self.admin)
        order_obj = Order.objects.get(order_number=order_data["order_number"])
        ship_res = self.client.patch(
            reverse("orders:admin-order-detail", kwargs={"pk": order_obj.id}),
            {"status": Order.Status.SHIPPED},
            format="json",
        )
        self.assertEqual(ship_res.status_code, status.HTTP_200_OK)
        self.assertEqual(ship_res.json()["data"]["status"], Order.Status.SHIPPED)

        dash_res = self.client.get(reverse("core:admin-dashboard-summary"))
        self.assertEqual(dash_res.status_code, status.HTTP_200_OK)
        dash = dash_res.json()["data"]
        self.assertEqual(Decimal(dash["revenue"]), Decimal(order_data["total"]))
        self.assertEqual(dash["orders"]["shipped"], 1)
        self.assertEqual(dash["catalog"]["active_products"], 39)
