from decimal import Decimal
import uuid
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from cart.models import Cart
from catalog.models import Product, ProductVariant
from inventory.models import Inventory

User = get_user_model()


class CartPhase6APITests(APITestCase):
    """Verify guest/authenticated Cart CRUD, stock caps, clear, and login merge."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def setUp(self):
        self.cart_url = reverse("cart:cart-detail")
        self.add_url = reverse("cart:cart-item-add")
        self.clear_url = reverse("cart:cart-clear")
        self.merge_url = reverse("cart:cart-merge")
        self.p1 = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.p2 = Product.objects.get(slug="hp-527sf-series-5-27-fhd-monitor")

    def test_guest_cart_crud_stock_caps_and_isolation(self):
        # Set p1 stock to 3
        inv1 = self.p1.inventory
        inv1.quantity_on_hand = 3
        inv1.save()

        # First GET generates guest session_token in payload and X-Cart-Session header
        init_res = self.client.get(self.cart_url)
        self.assertEqual(init_res.status_code, status.HTTP_200_OK)
        session_token = init_res.json()["data"]["session_token"]
        self.assertIsNotNone(session_token)
        self.assertEqual(init_res.headers.get("X-Cart-Session"), session_token)

        headers = {"HTTP_X_CART_SESSION": session_token}

        # Exceeding stock on add fails
        too_much = self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "quantity": 4},
            format="json",
            **headers,
        )
        self.assertEqual(too_much.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", too_much.json()["errors"])

        # Add 2 units of p1
        add1 = self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "quantity": 2},
            format="json",
            **headers,
        )
        self.assertEqual(add1.status_code, status.HTTP_201_CREATED)
        data = add1.json()["data"]
        self.assertEqual(data["item_count"], 2)
        self.assertEqual(Decimal(data["subtotal"]), self.p1.price * 2)
        item_id = data["items"][0]["id"]

        # Incrementing by 2 more (total 4 > 3) fails
        add_over = self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "quantity": 2},
            format="json",
            **headers,
        )
        self.assertEqual(add_over.status_code, status.HTTP_400_BAD_REQUEST)

        # Another guest cannot modify this item
        other_headers = {"HTTP_X_CART_SESSION": str(uuid.uuid4())}
        item_url = reverse("cart:cart-item-detail", kwargs={"item_id": item_id})
        other_patch = self.client.patch(
            item_url,
            {"quantity": 1},
            format="json",
            **other_headers,
        )
        self.assertEqual(other_patch.status_code, status.HTTP_404_NOT_FOUND)

        # Valid PATCH updates quantity & subtotal
        patch_res = self.client.patch(item_url, {"quantity": 3}, format="json", **headers)
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.json()["data"]["item_count"], 3)
        self.assertEqual(Decimal(patch_res.json()["data"]["subtotal"]), self.p1.price * 3)

        # Add p2 and clear cart
        self.client.post(
            self.add_url,
            {"product_id": str(self.p2.id), "quantity": 1},
            format="json",
            **headers,
        )
        clear_res = self.client.delete(self.clear_url, **headers)
        self.assertEqual(clear_res.status_code, status.HTTP_200_OK)
        self.assertEqual(clear_res.json()["data"]["item_count"], 0)
        self.assertEqual(clear_res.json()["data"]["items"], [])

    def test_guest_to_user_cart_merge_respects_stock_cap(self):
        inv1 = self.p1.inventory
        inv1.quantity_on_hand = 4
        inv1.save()

        user = User.objects.create_user(
            email="shopper@example.com",
            password="StrongPassword!2026",
            first_name="Sam",
            last_name="Kibet",
        )

        # Guest adds 3 of p1 and 1 of p2
        guest_token = str(uuid.uuid4())
        guest_headers = {"HTTP_X_CART_SESSION": guest_token}
        self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "quantity": 3},
            format="json",
            **guest_headers,
        )
        self.client.post(
            self.add_url,
            {"product_id": str(self.p2.id), "quantity": 1},
            format="json",
            **guest_headers,
        )

        # Authenticated user already has 2 of p1
        self.client.force_authenticate(user=user)
        self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "quantity": 2},
            format="json",
        )

        # Merge guest cart into user cart: p1 capped at 4 (not 5), p2 added (qty 1)
        merge_res = self.client.post(self.merge_url, {}, format="json", **guest_headers)
        self.assertEqual(merge_res.status_code, status.HTTP_200_OK)
        merged = merge_res.json()["data"]
        self.assertEqual(merged["item_count"], 5)
        items_by_slug = {item["slug"]: item for item in merged["items"]}
        self.assertEqual(items_by_slug[self.p1.slug]["quantity"], 4)
        self.assertEqual(items_by_slug[self.p2.slug]["quantity"], 1)
        self.assertFalse(Cart.objects.filter(session_token=guest_token).exists())

    def test_variant_cart_pricing_and_delete_item(self):
        variant = ProductVariant.objects.create(
            product=self.p1,
            variant_name="32GB RAM",
            sku="DT-001051-32GB",
            price_override=Decimal("95000.00"),
        )
        Inventory.objects.create(variant=variant, quantity_on_hand=5)

        user = User.objects.create_user(
            email="variant@example.com",
            password="StrongPassword!2026",
            first_name="Ali",
            last_name="Hassan",
        )
        self.client.force_authenticate(user=user)

        res = self.client.post(
            self.add_url,
            {"product_id": str(self.p1.id), "variant_id": str(variant.id), "quantity": 2},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()["data"]
        self.assertEqual(Decimal(data["subtotal"]), Decimal("190000.00"))
        item_id = data["items"][0]["id"]

        del_res = self.client.delete(
            reverse("cart:cart-item-detail", kwargs={"item_id": item_id})
        )
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.assertEqual(del_res.json()["data"]["item_count"], 0)
