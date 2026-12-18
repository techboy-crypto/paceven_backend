from decimal import Decimal
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Brand, Category, Product, ProductVariant
from inventory.models import Inventory


class InventoryPhase4Tests(APITestCase):
    """Verify Inventory stock rules, constraints, and real-time availability endpoint."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def test_inventory_status_transitions(self):
        product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        inv = product.inventory
        self.assertEqual(inv.stock_status, Inventory.StockStatus.IN_STOCK)
        self.assertEqual(inv.available_quantity, 20)

        inv.reserved_quantity = 16
        inv.save()
        self.assertEqual(inv.available_quantity, 4)
        self.assertEqual(inv.stock_status, Inventory.StockStatus.LOW_STOCK)

        inv.reserved_quantity = 20
        inv.save()
        self.assertEqual(inv.available_quantity, 0)
        self.assertEqual(inv.stock_status, Inventory.StockStatus.OUT_OF_STOCK)

    def test_inventory_constraints_enforce_target_and_reserved_cap(self):
        product = Product.objects.first()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Inventory.objects.create(quantity_on_hand=5, reserved_quantity=0)

        inv = product.inventory
        inv.reserved_quantity = inv.quantity_on_hand + 1
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                inv.save()

    def test_product_availability_endpoint_with_variants(self):
        product = Product.objects.get(slug="dell-xps-15-9520-i7-12700h-16gb")
        variant = ProductVariant.objects.create(
            product=product,
            variant_name="32GB / 1TB SSD",
            sku="DT-000842-32G",
            attributes={"RAM": "32GB", "Storage": "1TB"},
            price_override=Decimal("155000.00"),
            is_active=True,
        )
        Inventory.objects.create(
            variant=variant,
            quantity_on_hand=4,
            reserved_quantity=1,
            low_stock_threshold=5,
        )

        url = reverse("inventory:product-availability", kwargs={"slug": product.slug})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["slug"], product.slug)
        self.assertTrue(data["in_stock"])
        self.assertEqual(data["available_quantity"], 20)
        self.assertEqual(len(data["variants"]), 1)
        self.assertEqual(data["variants"][0]["sku"], "DT-000842-32G")
        self.assertEqual(data["variants"][0]["available_quantity"], 3)
        self.assertEqual(data["variants"][0]["stock_status"], "low_stock")
        self.assertEqual(data["variants"][0]["effective_price"], "155000.00")

    def test_product_availability_404_for_missing_or_inactive(self):
        Product.objects.filter(slug="hp-527sf-series-5-27-fhd-monitor").update(is_active=False)
        res = self.client.get(
            reverse(
                "inventory:product-availability",
                kwargs={"slug": "hp-527sf-series-5-27-fhd-monitor"},
            )
        )
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)
