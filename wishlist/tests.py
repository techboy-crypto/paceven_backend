from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Product

User = get_user_model()


class WishlistPhase6APITests(APITestCase):
    """Verify authenticated Wishlist list, toggle, and clear endpoints."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def setUp(self):
        self.list_url = reverse("wishlist:wishlist-list")
        self.toggle_url = reverse("wishlist:wishlist-toggle")
        self.clear_url = reverse("wishlist:wishlist-clear")
        self.user = User.objects.create_user(
            email="wish@example.com",
            password="StrongPassword!2026",
            first_name="Grace",
            last_name="Wanjiku",
        )
        self.p1 = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.p2 = Product.objects.get(slug="hp-527sf-series-5-27-fhd-monitor")

    def test_wishlist_requires_auth(self):
        self.assertEqual(self.client.get(self.list_url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.post(self.toggle_url, {"product_id": str(self.p1.id)}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_wishlist_toggle_list_and_clear(self):
        self.client.force_authenticate(user=self.user)

        add1 = self.client.post(
            self.toggle_url, {"product_id": str(self.p1.id)}, format="json"
        )
        self.assertEqual(add1.status_code, status.HTTP_200_OK)
        self.assertTrue(add1.json()["data"]["added"])
        self.assertEqual(add1.json()["data"]["wishlist_count"], 1)

        add2 = self.client.post(
            self.toggle_url, {"product_id": str(self.p2.id)}, format="json"
        )
        self.assertEqual(add2.json()["data"]["wishlist_count"], 2)

        list_res = self.client.get(self.list_url)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.json()["data"]), 2)

        # Toggle p1 again removes it
        remove1 = self.client.post(
            self.toggle_url, {"product_id": str(self.p1.id)}, format="json"
        )
        self.assertFalse(remove1.json()["data"]["added"])
        self.assertEqual(remove1.json()["data"]["wishlist_count"], 1)

        clear_res = self.client.delete(self.clear_url)
        self.assertEqual(clear_res.status_code, status.HTTP_200_OK)
        self.assertEqual(clear_res.json()["data"]["wishlist_count"], 0)
        self.assertEqual(self.client.get(self.list_url).json()["data"], [])
