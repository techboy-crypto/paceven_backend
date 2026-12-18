from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import ShippingAddress
from cart.models import Cart, CartItem
from catalog.models import Product
from inventory.models import Inventory
from orders.models import Order, ShippingMethod

User = get_user_model()


class OrdersPhase8APITests(APITestCase):
    """Verify shipping methods, atomic checkout, stock deduction, snapshots, and cancellation."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")
        call_command("seed_phase8")

    def setUp(self):
        self.shipping_url = reverse("orders:shipping-methods")
        self.orders_url = reverse("orders:order-list-create")
        self.user1 = User.objects.create_user(
            email="buyer1@example.com",
            password="StrongPassword!2026",
            first_name="Amina",
            last_name="Mwangi",
        )
        self.user2 = User.objects.create_user(
            email="buyer2@example.com",
            password="StrongPassword!2026",
            first_name="Brian",
            last_name="Otieno",
        )
        self.p1 = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.p2 = Product.objects.get(slug="hp-527sf-series-5-27-fhd-monitor")

    def test_shipping_methods_endpoint(self):
        res = self.client.get(self.shipping_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        codes = [m["code"] for m in res.json()["data"]]
        self.assertEqual(codes, ["standard", "express", "pickup"])

    def test_checkout_requires_auth_and_non_empty_cart(self):
        self.assertEqual(
            self.client.post(self.orders_url, {}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        self.client.force_authenticate(user=self.user1)
        empty_res = self.client.post(
            self.orders_url,
            {
                "shipping_method": "standard",
                "first_name": "Amina",
                "last_name": "Mwangi",
                "email": "buyer1@example.com",
                "phone": "+254 712 345 678",
                "street": "Westlands Rd",
                "city": "Nairobi",
            },
            format="json",
        )
        self.assertEqual(empty_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cart", empty_res.json()["errors"])

    def test_atomic_checkout_deducts_stock_preserves_immutable_snapshots_and_clears_cart(self):
        cart = Cart.objects.create(user=self.user1)
        CartItem.objects.create(cart=cart, product=self.p1, quantity=2)
        CartItem.objects.create(cart=cart, product=self.p2, quantity=1)
        original_p1_price = self.p1.price

        self.client.force_authenticate(user=self.user1)
        res = self.client.post(
            self.orders_url,
            {
                "shipping_method": "standard",
                "first_name": "Amina",
                "last_name": "Mwangi",
                "email": "buyer1@example.com",
                "phone": "+254 712 345 678",
                "street": "Westlands Business Park, Suite 402",
                "city": "Nairobi",
                "country": "Kenya",
                "postal_code": "00100",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        order_data = res.json()["data"]
        self.assertTrue(order_data["order_number"].startswith("DT-"))
        self.assertEqual(order_data["status"], "pending")
        expected_subtotal = (original_p1_price * 2) + self.p2.price
        self.assertEqual(Decimal(order_data["subtotal"]), expected_subtotal)
        self.assertEqual(Decimal(order_data["shipping_cost"]), Decimal("500.00"))
        self.assertEqual(Decimal(order_data["total"]), expected_subtotal + Decimal("500.00"))

        # Inventory deducted
        self.assertEqual(Inventory.objects.get(product=self.p1).quantity_on_hand, 18)
        self.assertEqual(Inventory.objects.get(product=self.p2).quantity_on_hand, 19)

        # Cart cleared
        self.assertEqual(cart.items.count(), 0)

        # Mutate product price & name afterwards -> OrderItem snapshot stays immutable
        self.p1.price = Decimal("99999.00")
        self.p1.name = "Changed Product Name"
        self.p1.save()

        detail_url = reverse("orders:order-detail", kwargs={"order_number": order_data["order_number"]})
        detail_res = self.client.get(detail_url)
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        snap_item = next(
            i for i in detail_res.json()["data"]["items"] if i["sku_snapshot"] == self.p1.sku
        )
        self.assertEqual(Decimal(snap_item["unit_price"]), original_p1_price)
        self.assertNotEqual(snap_item["product_name_snapshot"], "Changed Product Name")

    def test_checkout_with_saved_address_and_oversell_prevention(self):
        inv = self.p1.inventory
        inv.quantity_on_hand = 2
        inv.save()

        addr = ShippingAddress.objects.create(
            user=self.user1,
            label="Office",
            full_name="Amina Mwangi",
            phone="+254 712 345 678",
            street="Westlands Park",
            city="Nairobi",
            is_default=True,
        )

        # Both users put 2 units in their carts while stock is 2
        c1 = Cart.objects.create(user=self.user1)
        CartItem.objects.create(cart=c1, product=self.p1, quantity=2)
        c2 = Cart.objects.create(user=self.user2)
        CartItem.objects.create(cart=c2, product=self.p1, quantity=2)

        # User1 checks out first -> succeeds, stock drops to 0
        self.client.force_authenticate(user=self.user1)
        ok_res = self.client.post(
            self.orders_url,
            {"shipping_method": "pickup", "address_id": str(addr.id)},
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)
        inv.refresh_from_db()
        self.assertEqual(inv.quantity_on_hand, 0)
        self.assertEqual(inv.stock_status, Inventory.StockStatus.OUT_OF_STOCK)

        # User2 attempts checkout -> rejected cleanly without negative inventory
        self.client.force_authenticate(user=self.user2)
        fail_res = self.client.post(
            self.orders_url,
            {
                "shipping_method": "standard",
                "first_name": "Brian",
                "last_name": "Otieno",
                "email": "buyer2@example.com",
                "phone": "+254 700 111 222",
                "street": "Kilimani Rd",
                "city": "Nairobi",
            },
            format="json",
        )
        self.assertEqual(fail_res.status_code, status.HTTP_400_BAD_REQUEST)
        inv.refresh_from_db()
        self.assertEqual(inv.quantity_on_hand, 0)

    def test_order_cancel_restores_stock_and_blocks_non_pending_or_cross_user(self):
        cart = Cart.objects.create(user=self.user1)
        CartItem.objects.create(cart=cart, product=self.p1, quantity=3)

        self.client.force_authenticate(user=self.user1)
        create_res = self.client.post(
            self.orders_url,
            {
                "shipping_method": "express",
                "first_name": "Amina",
                "last_name": "Mwangi",
                "email": "buyer1@example.com",
                "phone": "+254 712 345 678",
                "street": "Westlands Rd",
                "city": "Nairobi",
            },
            format="json",
        )
        order_number = create_res.json()["data"]["order_number"]
        self.assertEqual(Inventory.objects.get(product=self.p1).quantity_on_hand, 17)

        # Cross-user access returns 403
        self.client.force_authenticate(user=self.user2)
        detail_url = reverse("orders:order-detail", kwargs={"order_number": order_number})
        cancel_url = reverse("orders:order-cancel", kwargs={"order_number": order_number})
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post(cancel_url, {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Owner cancels pending order -> stock restored to 20
        self.client.force_authenticate(user=self.user1)
        cancel_res = self.client.post(cancel_url, {}, format="json")
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_res.json()["data"]["status"], "cancelled")
        self.assertEqual(Inventory.objects.get(product=self.p1).quantity_on_hand, 20)

        # Cancelling an already-cancelled order fails cleanly
        second_cancel = self.client.post(cancel_url, {}, format="json")
        self.assertEqual(second_cancel.status_code, status.HTTP_400_BAD_REQUEST)

        # Paginated list returns only user1's orders
        list_res = self.client.get(self.orders_url)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.json()["data"]["pagination"]["count"], 1)
