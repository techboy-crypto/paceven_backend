from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Product
from orders.models import Order
from promotions.models import Banner, Coupon

User = get_user_model()


class PromotionsPhase3APITests(APITestCase):
    """Verify homepage HeroSlider and PromoBento banner endpoints."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase3", "--images-dir", "__nonexistent__")

    def test_banners_list_and_placement_filters(self):
        url = reverse("promotions:banner-list")

        all_res = self.client.get(url)
        self.assertEqual(all_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(all_res.json()["data"]), 8)

        hero_res = self.client.get(url, {"placement": "hero"})
        self.assertEqual(hero_res.status_code, status.HTTP_200_OK)
        hero_data = hero_res.json()["data"]
        self.assertEqual(len(hero_data), 3)
        self.assertEqual(hero_data[0]["slot_key"], "slide-monitor")
        self.assertEqual(hero_data[0]["price"], "25000.00")

        bento_res = self.client.get(url, {"placement": "bento"})
        self.assertEqual(bento_res.status_code, status.HTTP_200_OK)
        bento_data = bento_res.json()["data"]
        self.assertEqual(len(bento_data), 5)
        self.assertEqual([b["slot_key"] for b in bento_data], [
            "col1Top",
            "col1Bottom",
            "col2Center",
            "col3Top",
            "col3Bottom",
        ])

    def test_inactive_banners_hidden(self):
        Banner.objects.filter(slot_key="col3Bottom").update(is_active=False)
        res = self.client.get(reverse("promotions:banner-list"), {"placement": "bento"})
        self.assertEqual(len(res.json()["data"]), 4)


class CouponPhase10APITests(APITestCase):
    """Verify cart coupon apply/remove, edge cases, and checkout discount persistence."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")
        call_command("seed_phase8")
        call_command("seed_phase10")

    def setUp(self):
        self.user = User.objects.create_user(
            email="shopper@example.com",
            password="StrongPassword!2026",
            first_name="Wanjiku",
            last_name="Kariuki",
        )
        self.product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.cart_add_url = reverse("cart:cart-item-add")
        self.apply_coupon_url = reverse("cart:cart-apply-coupon")
        self.remove_coupon_url = reverse("cart:cart-remove-coupon")
        self.clear_cart_url = reverse("cart:cart-clear")
        self.orders_url = reverse("orders:order-list-create")

    def test_guest_apply_remove_and_clear_coupon(self):
        # Empty cart cannot apply a coupon
        empty_res = self.client.post(
            self.apply_coupon_url, {"code": "DUKA10"}, format="json"
        )
        self.assertEqual(empty_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Add item as guest and capture X-Cart-Session
        add_res = self.client.post(
            self.cart_add_url,
            {"product_id": str(self.product.id), "quantity": 1},
            format="json",
        )
        self.assertEqual(add_res.status_code, status.HTTP_201_CREATED)
        session_token = add_res.headers["X-Cart-Session"]

        # Apply lowercase DUKA10 -> 10% discount calculated server-side
        apply_res = self.client.post(
            self.apply_coupon_url,
            {"code": "duka10"},
            format="json",
            HTTP_X_CART_SESSION=session_token,
        )
        self.assertEqual(apply_res.status_code, status.HTTP_200_OK)
        data = apply_res.json()["data"]
        expected_discount = (self.product.price * Decimal("0.10")).quantize(Decimal("0.01"))
        self.assertEqual(data["coupon"]["code"], "DUKA10")
        self.assertEqual(data["discount_amount"], f"{expected_discount:.2f}")
        self.assertEqual(
            Decimal(data["total_after_discount"]),
            self.product.price - expected_discount,
        )

        # Remove coupon detaches discount
        remove_res = self.client.delete(
            self.remove_coupon_url,
            HTTP_X_CART_SESSION=session_token,
        )
        self.assertEqual(remove_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(remove_res.json()["data"]["coupon"])
        self.assertEqual(remove_res.json()["data"]["discount_amount"], "0.00")

        # Apply fixed SAVE500 then clear cart -> clear also detaches coupon
        self.client.post(
            self.apply_coupon_url,
            {"code": "SAVE500"},
            format="json",
            HTTP_X_CART_SESSION=session_token,
        )
        clear_res = self.client.delete(
            self.clear_cart_url,
            HTTP_X_CART_SESSION=session_token,
        )
        self.assertEqual(clear_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(clear_res.json()["data"]["coupon"])
        self.assertEqual(clear_res.json()["data"]["subtotal"], "0.00")

    def test_coupon_validation_edge_cases(self):
        self.client.force_authenticate(user=self.user)
        self.client.post(
            self.cart_add_url,
            {"product_id": str(self.product.id), "quantity": 1},
            format="json",
        )
        now = timezone.now()

        Coupon.objects.create(
            code="EXPIRED10",
            discount_type=Coupon.DiscountType.PERCENT,
            value=Decimal("10.00"),
            valid_to=now - timedelta(days=1),
            is_active=True,
        )
        Coupon.objects.create(
            code="FUTURE10",
            discount_type=Coupon.DiscountType.PERCENT,
            value=Decimal("10.00"),
            valid_from=now + timedelta(days=2),
            is_active=True,
        )
        Coupon.objects.create(
            code="INACTIVE10",
            discount_type=Coupon.DiscountType.PERCENT,
            value=Decimal("10.00"),
            is_active=False,
        )
        Coupon.objects.create(
            code="HIGHMIN",
            discount_type=Coupon.DiscountType.FIXED,
            value=Decimal("5000.00"),
            min_order_amount=self.product.price + Decimal("10000.00"),
            is_active=True,
        )
        Coupon.objects.create(
            code="MAXEDOUT",
            discount_type=Coupon.DiscountType.FIXED,
            value=Decimal("500.00"),
            max_uses=2,
            used_count=2,
            is_active=True,
        )

        for invalid_code in ["EXPIRED10", "FUTURE10", "INACTIVE10", "HIGHMIN", "MAXEDOUT", "UNKNOWN"]:
            res = self.client.post(
                self.apply_coupon_url,
                {"code": invalid_code},
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, invalid_code)

    def test_checkout_applies_coupon_discount_and_increments_used_count(self):
        self.client.force_authenticate(user=self.user)
        self.client.post(
            self.cart_add_url,
            {"product_id": str(self.product.id), "quantity": 1},
            format="json",
        )
        self.client.post(
            self.apply_coupon_url,
            {"code": "DUKA10"},
            format="json",
        )

        order_res = self.client.post(
            self.orders_url,
            {
                "shipping_method": "standard",
                "first_name": "Wanjiku",
                "last_name": "Kariuki",
                "email": "shopper@example.com",
                "phone": "+254712000111",
                "street": "Kilimani Rd",
                "city": "Nairobi",
            },
            format="json",
        )
        self.assertEqual(order_res.status_code, status.HTTP_201_CREATED)
        order_data = order_res.json()["data"]
        expected_discount = (self.product.price * Decimal("0.10")).quantize(Decimal("0.01"))
        expected_total = self.product.price - expected_discount + Decimal("500.00")

        self.assertEqual(order_data["coupon_code"], "DUKA10")
        self.assertEqual(order_data["discount_amount"], f"{expected_discount:.2f}")
        self.assertEqual(order_data["total"], f"{expected_total:.2f}")

        coupon = Coupon.objects.get(code="DUKA10")
        self.assertEqual(coupon.used_count, 1)
        order = Order.objects.get(order_number=order_data["order_number"])
        self.assertEqual(order.coupon_id, coupon.id)
