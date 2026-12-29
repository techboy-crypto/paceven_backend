import logging
import tempfile
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

from django.test import TestCase, override_settings
from PIL import Image

from catalog.models import Category, Product
from wordpress_product_migration import (
    MigrationLock,
    WordPressCatalogMigrator,
    extract_html_content,
    order_wp_categories,
)


def _make_png_bytes(color=(30, 100, 200)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buf, format="PNG")
    return buf.getvalue()


class WordPressMigrationTests(TestCase):
    """Verify idempotent WordPress migration onto existing Django fields without schema changes."""

    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.logger = logging.getLogger("test_wp_migration")
        self.logger.handlers.clear()
        self.logger.addHandler(logging.NullHandler())

    def _build_mock_client(self, categories, brands, products, img_map):
        client = MagicMock()
        client.base_url = "https://example.com/wp"
        client.authenticate.return_value = "cookie_nonce"

        def _fetch(ep, extra_params=None):
            if ep == "/wp-json/wc/v3/products/categories":
                return list(categories)
            if ep == "/wp-json/wc/v3/products/brands":
                return list(brands)
            if ep == "/wp-json/wc/v3/products":
                return list(products)
            return []

        client.fetch_all_paginated.side_effect = _fetch
        client.download_image.side_effect = lambda url: img_map[url]
        return client

    def test_html_extraction_and_category_ordering(self):
        text, bullets = extract_html_content(
            "<ul><li>Feature A: 16GB</li><li>Feature B &amp; More</li></ul><p>Fast laptop.</p>"
        )
        self.assertEqual(bullets, ["Feature A: 16GB", "Feature B & More"])
        self.assertIn("Fast laptop.", text)

        ordered = order_wp_categories(
            [
                {"id": 3, "parent": 2, "menu_order": 0},
                {"id": 2, "parent": 1, "menu_order": 0},
                {"id": 1, "parent": 0, "menu_order": 0},
            ]
        )
        self.assertEqual([c["id"] for c in ordered], [1, 2, 3])

    def test_idempotent_import_update_unpublish_and_image_dedup(self):
        img1 = _make_png_bytes((200, 50, 50))
        img2 = _make_png_bytes((50, 200, 50))
        cat_img = _make_png_bytes((50, 50, 200))
        state_file = Path(self.media_dir.name) / "wp_sync_state.json"

        wp_cats = [
            {
                "id": 100,
                "name": "Computers &amp; Laptops",
                "slug": "computers-laptops",
                "parent": 0,
                "description": "<p>All laptops</p>",
                "menu_order": 1,
                "count": 1,
                "image": {"id": 500, "src": "https://cdn.example.com/cat.png"},
            },
            {
                "id": 101,
                "name": "Business Laptops",
                "slug": "business-laptops",
                "parent": 100,
                "description": "",
                "menu_order": 2,
                "count": 1,
                "image": None,
            },
        ]
        wp_brands = [{"id": 200, "name": "Dell", "slug": "dell", "image": None}]
        wp_prods = [
            {
                "id": 9001,
                "name": "Dell Latitude 7440 &amp; Dock Very Long Enterprise Workstation Edition Laptop",
                "slug": "dell-latitude-7440-very-long-enterprise-workstation-edition-laptop-model-1234",
                "type": "simple",
                "status": "publish",
                "catalog_visibility": "visible",
                "featured": True,
                "description": "<p>Full description</p>",
                "short_description": "<ul><li>CPU: Intel Core i7</li><li>RAM: 16GB</li></ul>",
                "sku": "LAT-7440",
                "price": "125000",
                "regular_price": "140000",
                "sale_price": "125000",
                "on_sale": True,
                "manage_stock": True,
                "stock_quantity": 8,
                "stock_status": "instock",
                "average_rating": "4.5",
                "rating_count": 3,
                "total_sales": 2,
                "categories": [
                    {"id": 101, "name": "Business Laptops", "slug": "business-laptops"},
                    {"id": 100, "name": "Computers &amp; Laptops", "slug": "computers-laptops"},
                ],
                "brands": [{"id": 200, "name": "Dell", "slug": "dell"}],
                "tags": [{"id": 1, "name": "Laptop"}],
                "attributes": [{"name": "Processor", "options": ["Core i7-1365U"]}],
                "images": [
                    {"id": 701, "src": "https://cdn.example.com/p1.png", "alt": "Front"},
                    {"id": 702, "src": "https://cdn.example.com/p2.png", "alt": "Side"},
                ],
                "meta_data": [],
            }
        ]
        img_map = {
            "https://cdn.example.com/cat.png": cat_img,
            "https://cdn.example.com/p1.png": img1,
            "https://cdn.example.com/p2.png": img2,
        }

        with override_settings(MEDIA_ROOT=self.media_dir.name):
            # Run 1: initial import onto existing schema
            c1 = self._build_mock_client(wp_cats, wp_brands, wp_prods, img_map)
            s1 = WordPressCatalogMigrator(
                client=c1, logger=self.logger, export_path=None, state_path=state_file
            ).run()

            self.assertEqual(s1.categories_inserted, 2)
            self.assertEqual(s1.products_inserted, 1)
            self.assertEqual(s1.product_images_downloaded, 2)
            self.assertEqual(s1.category_images_downloaded, 1)

            prod = Product.objects.get(sku="LAT-7440")
            original_uuid = prod.id
            self.assertEqual(
                prod.name,
                "Dell Latitude 7440 & Dock Very Long Enterprise Workstation Edition Laptop",
            )
            self.assertEqual(prod.price, Decimal("125000.00"))
            self.assertEqual(prod.previous_price, Decimal("140000.00"))
            self.assertEqual(prod.category.slug, "computers-laptops")
            self.assertEqual(prod.subcategory.slug, "business-laptops")
            self.assertEqual(prod.highlights, ["CPU: Intel Core i7", "RAM: 16GB"])
            self.assertEqual(prod.specs.get("Processor"), "Core i7-1365U")
            self.assertEqual(prod.inventory.quantity_on_hand, 8)
            self.assertEqual(prod.images.count(), 2)

            # Run 2: repeat sync -> zero inserts, zero updates, zero image downloads
            c2 = self._build_mock_client(wp_cats, wp_brands, wp_prods, img_map)
            s2 = WordPressCatalogMigrator(
                client=c2, logger=self.logger, export_path=None, state_path=state_file
            ).run()
            self.assertEqual(s2.categories_inserted, 0)
            self.assertEqual(s2.categories_updated, 0)
            self.assertEqual(s2.products_inserted, 0)
            self.assertEqual(s2.products_updated, 0)
            self.assertEqual(s2.products_skipped, 1)
            self.assertEqual(s2.product_images_downloaded, 0)
            self.assertEqual(s2.category_images_downloaded, 0)
            self.assertEqual(c2.download_image.call_count, 0)

            # Run 2b: repeat sync WITHOUT state file -> STILL zero duplicates purely from DB fields!
            state_file.unlink()
            c2b = self._build_mock_client(wp_cats, wp_brands, wp_prods, img_map)
            s2b = WordPressCatalogMigrator(
                client=c2b, logger=self.logger, export_path=None, state_path=state_file
            ).run()
            self.assertEqual(s2b.categories_inserted, 0)
            self.assertEqual(s2b.categories_updated, 0)
            self.assertEqual(s2b.products_inserted, 0)
            self.assertEqual(s2b.products_updated, 0)
            self.assertEqual(s2b.products_skipped, 1)
            self.assertEqual(c2b.download_image.call_count, 0)

            # Run 3: WordPress price changes and product becomes draft -> updates in-place, preserves UUID
            wp_prods_updated = [dict(wp_prods[0])]
            wp_prods_updated[0]["sale_price"] = ""
            wp_prods_updated[0]["price"] = "139000"
            wp_prods_updated[0]["status"] = "draft"
            c3 = self._build_mock_client(wp_cats, wp_brands, wp_prods_updated, img_map)
            s3 = WordPressCatalogMigrator(
                client=c3, logger=self.logger, export_path=None, state_path=state_file
            ).run()
            self.assertEqual(s3.products_updated, 1)
            self.assertEqual(s3.product_images_downloaded, 0)
            self.assertEqual(s3.images_reused, 2)

            prod.refresh_from_db()
            self.assertEqual(prod.id, original_uuid)
            self.assertEqual(prod.price, Decimal("139000.00"))
            self.assertFalse(prod.is_active)
            self.assertEqual(prod.images.count(), 2)

            # Run 4: Product removed from WordPress response -> NOT automatically deleted from DB
            c4 = self._build_mock_client(wp_cats, wp_brands, [], img_map)
            WordPressCatalogMigrator(
                client=c4, logger=self.logger, export_path=None, state_path=state_file
            ).run()
            self.assertTrue(Product.objects.filter(pk=original_uuid).exists())

    def test_migration_lock_prevents_concurrent_runs(self):
        lock_file = Path(self.media_dir.name) / "test.lock"
        with MigrationLock(lock_file, wait=False):
            with self.assertRaises(RuntimeError):
                with MigrationLock(lock_file, wait=False):
                    pass
