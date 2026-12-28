from decimal import Decimal
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Brand, Category, Product, ProductVariant
from inventory.models import Inventory


class CatalogPhase3APITests(APITestCase):
    """Verify category tree, shortcut cards, category detail breadcrumbs, and brand list."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase3", "--images-dir", "__nonexistent__")

    def test_seed_counts_and_idempotency(self):
        initial_cats = Category.objects.count()
        initial_brands = Brand.objects.count()
        self.assertEqual(Category.objects.filter(parent__isnull=True).count(), 8)
        self.assertEqual(Category.objects.filter(is_shortcut=True).count(), 8)
        self.assertEqual(initial_brands, 18)

        # Running seed again should not duplicate records
        call_command("seed_phase3", "--images-dir", "__nonexistent__")
        self.assertEqual(Category.objects.count(), initial_cats)
        self.assertEqual(Brand.objects.count(), initial_brands)

    def test_category_tree_nesting_and_query_count(self):
        url = reverse("catalog:category-tree")
        with self.assertNumQueries(3):
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertTrue(body["success"])
        tree = body["data"]
        self.assertEqual(len(tree), 8)

        computing = next(c for c in tree if c["slug"] == "computing")
        laptops = next(s for s in computing["subcategories"] if s["slug"] == "laptops")
        leaf_slugs = {item["slug"] for item in laptops["items"]}
        self.assertIn("dell-laptops", leaf_slugs)
        self.assertIn("asus-laptops", leaf_slugs)

    def test_inactive_categories_excluded_from_tree(self):
        Category.objects.filter(slug="asus-laptops").update(is_active=False)
        response = self.client.get(reverse("catalog:category-tree"))
        computing = next(c for c in response.json()["data"] if c["slug"] == "computing")
        laptops = next(s for s in computing["subcategories"] if s["slug"] == "laptops")
        leaf_slugs = {item["slug"] for item in laptops["items"]}
        self.assertNotIn("asus-laptops", leaf_slugs)

    def test_shortcut_categories_endpoint(self):
        response = self.client.get(reverse("catalog:category-shortcuts"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(len(data), 8)
        self.assertEqual(data[0]["slug"], "laptops")
        self.assertEqual(data[0]["label"], "Laptops")
        self.assertTrue(data[0]["gradient"].startswith("linear-gradient"))

    def test_category_detail_breadcrumbs_and_404(self):
        response = self.client.get(
            reverse("catalog:category-detail", kwargs={"slug": "dell-laptops"})
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["slug"], "dell-laptops")
        self.assertEqual(
            [b["slug"] for b in data["breadcrumbs"]],
            ["computing", "laptops", "dell-laptops"],
        )

        missing = self.client.get(
            reverse("catalog:category-detail", kwargs={"slug": "does-not-exist"})
        )
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(missing.json()["success"])

    def test_brand_list_and_search(self):
        res_all = self.client.get(reverse("catalog:brand-list"))
        self.assertEqual(res_all.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_all.json()["data"]), 18)

        res_search = self.client.get(reverse("catalog:brand-list"), {"search": "Del"})
        self.assertEqual(res_search.status_code, status.HTTP_200_OK)
        names = [b["name"] for b in res_search.json()["data"]]
        self.assertEqual(names, ["Dell"])


class CatalogPhase4APITests(APITestCase):
    """Verify 39-product seed, PDP detail payload, zero N+1 queries, and related products."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def test_seed_39_products_and_idempotency(self):
        self.assertEqual(Product.objects.count(), 39)
        self.assertEqual(Inventory.objects.filter(product__isnull=False).count(), 39)
        call_command("seed_phase4", "--images-dir", "__nonexistent__")
        self.assertEqual(Product.objects.count(), 39)

    def test_pdp_detail_payload_and_zero_n_plus_one(self):
        product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        for idx in range(2):
            variant = ProductVariant.objects.create(
                product=product,
                variant_name=f"Variant {idx}",
                sku=f"DT-001051-V{idx}",
                attributes={"RAM": f"{16 + idx * 16}GB"},
                price_override=Decimal("82000.00") + idx * 5000,
                is_active=True,
            )
            Inventory.objects.create(variant=variant, quantity_on_hand=6)

        url = reverse("catalog:product-detail", kwargs={"slug": product.slug})
        # 1: Product + select_related, 2: ProductImage prefetch, 3: ProductVariant + Inventory prefetch
        with self.assertNumQueries(3):
            response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["sku"], "DT-001051")
        self.assertEqual(data["brand"], "ASUS")
        self.assertEqual(data["category"], "computing")
        self.assertEqual(data["subcategory"], "laptops")
        self.assertEqual(data["leaf_category"], "asus-laptops")
        self.assertEqual(data["discount_percent"], 9)
        self.assertEqual(data["stock_status"], "in_stock")
        self.assertEqual(data["available_quantity"], 20)
        self.assertEqual(len(data["variants"]), 2)
        self.assertGreater(len(data["highlights"]), 0)
        self.assertIn("Processor", data["specs"])
        self.assertEqual(
            [b["slug"] for b in data["breadcrumbs"]],
            ["computing", "laptops", "asus-laptops"],
        )

    def test_pdp_detail_404_for_missing_or_inactive(self):
        Product.objects.filter(slug="asus-vivobook-14-x1404-core-5-120u").update(is_active=False)
        res_inactive = self.client.get(
            reverse(
                "catalog:product-detail",
                kwargs={"slug": "asus-vivobook-14-x1404-core-5-120u"},
            )
        )
        self.assertEqual(res_inactive.status_code, status.HTTP_404_NOT_FOUND)

        res_missing = self.client.get(
            reverse("catalog:product-detail", kwargs={"slug": "non-existent-item"})
        )
        self.assertEqual(res_missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_related_products_endpoint(self):
        slug = "asus-vivobook-14-x1404-i7-1355u"
        url = reverse("catalog:product-related", kwargs={"slug": slug})
        with self.assertNumQueries(3):
            response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        items = response.json()["data"]
        self.assertGreater(len(items), 0)
        self.assertLessEqual(len(items), 8)
        self.assertNotIn(slug, [item["slug"] for item in items])
        for item in items:
            self.assertTrue(
                item["category"] == "computing" or item["brand"] == "ASUS"
            )


class CatalogPhase5APITests(APITestCase):
    """Verify paginated catalog search, multi-filters, sorting, facets, and autocomplete."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def test_paginated_product_list_envelope(self):
        url = reverse("catalog:product-list")
        response = self.client.get(url, {"page": 2, "page_size": 8})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertTrue(body["success"])
        self.assertIsNone(body["errors"])
        self.assertEqual(len(body["data"]["items"]), 8)
        pagination = body["data"]["pagination"]
        self.assertEqual(pagination["count"], 39)
        self.assertEqual(pagination["page"], 2)
        self.assertEqual(pagination["page_size"], 8)
        self.assertEqual(pagination["total_pages"], 5)

    def test_combined_filters_and_price_ordering(self):
        url = reverse("catalog:product-list")
        response = self.client.get(
            url,
            {
                "brand": "Dell",
                "min_price": "50000",
                "on_sale": "true",
                "ordering": "price",
                "page_size": 36,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        items = response.json()["data"]["items"]
        self.assertGreater(len(items), 0)
        prices = [Decimal(item["price"]) for item in items]
        self.assertEqual(prices, sorted(prices))
        for item in items:
            self.assertEqual(item["brand"], "Dell")
            self.assertGreaterEqual(Decimal(item["price"]), Decimal("50000"))
            self.assertIsNotNone(item["previous_price"])
            self.assertGreater(Decimal(item["previous_price"]), Decimal(item["price"]))

    def test_multi_brand_category_stock_rating_and_keyword_filters(self):
        url = reverse("catalog:product-list")

        # Mark one ASUS product out of stock
        out_prod = Product.objects.get(slug="asus-vivobook-14-x1404-core-5-120u")
        out_inv = out_prod.inventory
        out_inv.quantity_on_hand = 0
        out_inv.save()

        res = self.client.get(
            url,
            {
                "category": "computing",
                "brand": "Dell,ASUS",
                "in_stock": "true",
                "min_rating": "4.8",
                "page_size": 36,
            },
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        items = res.json()["data"]["items"]
        self.assertGreater(len(items), 0)
        slugs = {item["slug"] for item in items}
        self.assertNotIn(out_prod.slug, slugs)
        for item in items:
            self.assertEqual(item["category"], "computing")
            self.assertIn(item["brand"], {"Dell", "ASUS"})
            self.assertGreaterEqual(Decimal(item["rating"]), Decimal("4.8"))

        # Keyword search matching SKU
        sku_res = self.client.get(url, {"q": "DT-001051"})
        self.assertEqual(sku_res.status_code, status.HTTP_200_OK)
        sku_items = sku_res.json()["data"]["items"]
        self.assertEqual(len(sku_items), 1)
        self.assertEqual(sku_items[0]["sku"], "DT-001051")

    def test_sorting_modes_discount_rating_and_price_desc(self):
        url = reverse("catalog:product-list")

        disc_res = self.client.get(url, {"on_sale": "true", "ordering": "discount", "page_size": 24})
        disc_items = disc_res.json()["data"]["items"]
        discounts = [item["discount_percent"] for item in disc_items]
        self.assertGreater(len(discounts), 1)
        self.assertEqual(discounts, sorted(discounts, reverse=True))

        rating_res = self.client.get(url, {"ordering": "rating", "page_size": 24})
        ratings = [Decimal(item["rating"]) for item in rating_res.json()["data"]["items"]]
        self.assertEqual(ratings, sorted(ratings, reverse=True))

        desc_res = self.client.get(url, {"ordering": "-price", "page_size": 24})
        prices_desc = [Decimal(item["price"]) for item in desc_res.json()["data"]["items"]]
        self.assertEqual(prices_desc, sorted(prices_desc, reverse=True))

    def test_product_facets_endpoint(self):
        url = reverse("catalog:product-facets")
        res = self.client.get(url, {"category": "computing"})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()["data"]
        self.assertGreater(data["total_count"], 0)
        self.assertGreater(Decimal(str(data["max_price"])), Decimal(str(data["min_price"])))
        brand_names = {b["name"] for b in data["brands"]}
        self.assertIn("Dell", brand_names)
        self.assertIn("ASUS", brand_names)
        subcat_slugs = {s["slug"] for s in data["subcategories"]}
        self.assertIn("laptops", subcat_slugs)

    def test_search_autocomplete_endpoint(self):
        url = reverse("catalog:search-autocomplete")

        empty_res = self.client.get(url)
        self.assertEqual(empty_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            empty_res.json()["data"],
            {"categories": [], "products": [], "total": 0},
        )

        res = self.client.get(url, {"q": "Laptop"})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()["data"]
        self.assertGreater(len(data["categories"]), 0)
        self.assertLessEqual(len(data["categories"]), 4)
        self.assertGreater(len(data["products"]), 0)
        self.assertLessEqual(len(data["products"]), 5)
        self.assertGreaterEqual(data["total"], len(data["products"]))
        laptops_cat = next(
            (c for c in data["categories"] if c["slug"] == "laptops"),
            None,
        )
        self.assertIsNotNone(laptops_cat)
        self.assertEqual(laptops_cat["parent_name"], "Computing")


class CatalogPhase6CompareAPITests(APITestCase):
    """Verify public product comparison endpoint up to MAX_COMPARE = 4."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def test_compare_by_slugs_and_ids_preserves_order(self):
        url = reverse("catalog:product-compare")
        products = list(Product.objects.order_by("sku")[:3])
        slug_order = [products[2].slug, products[0].slug, products[1].slug]

        res_slugs = self.client.get(url, {"slugs": ",".join(slug_order)})
        self.assertEqual(res_slugs.status_code, status.HTTP_200_OK)
        returned = res_slugs.json()["data"]
        self.assertEqual([item["slug"] for item in returned], slug_order)
        self.assertIn("compare_specs", returned[0])
        self.assertIn("processor", returned[0]["compare_specs"])

        res_ids = self.client.get(url, {"ids": f"{products[1].id},{products[0].id}"})
        self.assertEqual(res_ids.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in res_ids.json()["data"]],
            [str(products[1].id), str(products[0].id)],
        )

    def test_compare_rejects_more_than_4_products_and_invalid_uuid(self):
        url = reverse("catalog:product-compare")
        five_slugs = list(Product.objects.values_list("slug", flat=True)[:5])
        res_too_many = self.client.get(url, {"slugs": ",".join(five_slugs)})
        self.assertEqual(res_too_many.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(res_too_many.json()["success"])

        res_bad_uuid = self.client.get(url, {"ids": "not-a-uuid"})
        self.assertEqual(res_bad_uuid.status_code, status.HTTP_400_BAD_REQUEST)


class SyncProductsCommandTests(APITestCase):
    """Verify idempotent deployment product sync, duplicate prevention, and error handling."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase3", "--images-dir", "__nonexistent__")

    def test_sync_products_inserts_once_and_skips_existing_without_mutating(self):
        from io import StringIO

        out1 = StringIO()
        call_command("sync_products", "--images-dir", "__nonexistent__", stdout=out1)
        self.assertEqual(Product.objects.count(), 39)
        self.assertIn("inserted=39, skipped=0, failed=0", out1.getvalue())

        # Mutate an existing product & inventory as an admin would in production
        sample = Product.objects.get(sku="DT-001051")
        sample.price = Decimal("99999.00")
        sample.save(update_fields=["price", "updated_at"])
        sample.inventory.quantity_on_hand = 7
        sample.inventory.save()

        # Running again must skip all 39 and preserve existing production changes
        out2 = StringIO()
        call_command("sync_products", "--images-dir", "__nonexistent__", stdout=out2)
        self.assertEqual(Product.objects.count(), 39)
        self.assertIn("inserted=0, skipped=39, failed=0", out2.getvalue())

        sample.refresh_from_db()
        sample.inventory.refresh_from_db()
        self.assertEqual(sample.price, Decimal("99999.00"))
        self.assertEqual(sample.inventory.quantity_on_hand, 7)

    def test_sync_products_duplicate_prevention_dry_run_and_error_handling(self):
        import json
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.core.management.base import CommandError

        call_command("sync_products", "--images-dir", "__nonexistent__")
        existing = Product.objects.get(sku="DT-001051")

        payload = [
            # Duplicate by SKU
            {
                "sku": existing.sku,
                "slug": "different-slug-dup-sku",
                "name": "Duplicate SKU Product",
                "brand": "ASUS",
                "category": "computing",
                "price": 12000,
            },
            # Duplicate by slug
            {
                "sku": "NEW-SKU-901",
                "slug": existing.slug,
                "name": "Duplicate Slug Product",
                "brand": "ASUS",
                "category": "computing",
                "price": 12000,
            },
            # Duplicate by UUID
            {
                "id": str(existing.id),
                "sku": "NEW-SKU-902",
                "slug": "different-slug-dup-id",
                "name": "Duplicate UUID Product",
                "brand": "ASUS",
                "category": "computing",
                "price": 12000,
            },
            # Brand-new valid product
            {
                "sku": "PV-DEPLOY-001",
                "slug": "paceven-deploy-sync-monitor",
                "name": "Paceven Sync Test Monitor 27-Inch",
                "brand": "Dell",
                "category": "computing",
                "subcategory": "monitors",
                "price": 45000,
            },
            # Duplicate of the brand-new product within the same JSON batch
            {
                "sku": "PV-DEPLOY-001",
                "slug": "paceven-deploy-sync-monitor",
                "name": "Paceven Sync Test Monitor Duplicate",
                "brand": "Dell",
                "category": "computing",
                "price": 45000,
            },
            # Invalid entry (unknown category)
            {
                "sku": "PV-BAD-001",
                "slug": "paceven-bad-product",
                "name": "Invalid Category Product",
                "brand": "Dell",
                "category": "nonexistent-category",
                "price": 1000,
            },
        ]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", encoding="utf-8", delete=False
        ) as tmp:
            json.dump(payload, tmp)
            tmp_path = Path(tmp.name)

        try:
            # Dry run must not insert any rows
            dry_out = StringIO()
            dry_err = StringIO()
            call_command(
                "sync_products",
                "--file",
                str(tmp_path),
                "--dry-run",
                stdout=dry_out,
                stderr=dry_err,
            )
            self.assertEqual(Product.objects.count(), 39)
            self.assertIn("inserted=1, skipped=4, failed=1", dry_out.getvalue())

            # Live run with --fail-on-error inserts the valid new one and raises after logging failure
            live_out = StringIO()
            live_err = StringIO()
            with self.assertRaises(CommandError):
                call_command(
                    "sync_products",
                    "--file",
                    str(tmp_path),
                    "--fail-on-error",
                    "--images-dir",
                    "__nonexistent__",
                    stdout=live_out,
                    stderr=live_err,
                )

            self.assertEqual(Product.objects.count(), 40)
            self.assertTrue(Product.objects.filter(sku="PV-DEPLOY-001").exists())
            self.assertFalse(Product.objects.filter(sku="PV-BAD-001").exists())
            self.assertIn("PV-BAD-001", live_err.getvalue())
            self.assertIn("inserted=1, skipped=4, failed=1", live_out.getvalue())
        finally:
            tmp_path.unlink(missing_ok=True)


class SeedCategoryImagesCommandTests(APITestCase):
    """Verify idempotent shortcut category image seeding and API image URL generation."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase3", "--images-dir", "__nonexistent__")

    def test_seed_category_images_attaches_all_8_and_updates_api(self):
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                out = StringIO()
                call_command("seed_category_images", "--fail-on-missing", stdout=out)
                self.assertIn(
                    "total=8, attached=8, skipped=0, missing_categories=0, missing_files=0",
                    out.getvalue(),
                )

                response = self.client.get(reverse("catalog:category-shortcuts"))
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                data = response.json()["data"]
                self.assertEqual(len(data), 8)
                for item in data:
                    self.assertIsNotNone(item["image"])
                    self.assertIn("/media/categories/", item["image"])

                laptops = Category.objects.get(slug="laptops")
                self.assertTrue((Path(media_dir) / laptops.image.name).is_file())

    def test_seed_category_images_dry_run_idempotency_repair_and_force(self):
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.core.files.base import ContentFile
        from django.core.management.base import CommandError
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                # Dry run must not attach images
                dry_out = StringIO()
                call_command("seed_category_images", "--dry-run", "--fail-on-missing", stdout=dry_out)
                self.assertIn("DRY-RUN", dry_out.getvalue())
                self.assertIn("attached=8, skipped=0", dry_out.getvalue())
                self.assertEqual(Category.objects.get(slug="laptops").image.name, "")

                # Missing dir handling
                warn_err = StringIO()
                call_command("seed_category_images", "--images-dir", "__nonexistent__", stderr=warn_err)
                self.assertIn("not found", warn_err.getvalue())
                with self.assertRaises(CommandError):
                    call_command(
                        "seed_category_images",
                        "--images-dir",
                        "__nonexistent__",
                        "--fail-on-missing",
                        stderr=StringIO(),
                    )

                # Attach all 8, then verify re-run skips all 8
                call_command("seed_category_images", "--fail-on-missing", stdout=StringIO())
                rerun_out = StringIO()
                call_command("seed_category_images", "--fail-on-missing", stdout=rerun_out)
                self.assertIn("attached=0, skipped=8", rerun_out.getvalue())

                # Custom admin upload must be preserved on normal run
                laptops = Category.objects.get(slug="laptops")
                laptops.image.save("custom-laptop.png", ContentFile(b"custom-bytes"), save=True)
                custom_out = StringIO()
                call_command("seed_category_images", "--fail-on-missing", stdout=custom_out)
                laptops.refresh_from_db()
                self.assertTrue(laptops.image.name.endswith("custom-laptop.png"))
                self.assertIn("attached=0, skipped=8", custom_out.getvalue())

                # Missing seed file on disk must be restored automatically
                cameras = Category.objects.get(slug="cameras-photography")
                camera_path = Path(media_dir) / cameras.image.name
                camera_path.unlink()
                repair_out = StringIO()
                call_command("seed_category_images", "--fail-on-missing", stdout=repair_out)
                self.assertTrue(camera_path.is_file())
                self.assertIn("attached=1, skipped=7", repair_out.getvalue())

                # --force replaces all 8, including custom upload
                force_out = StringIO()
                call_command("seed_category_images", "--force", "--fail-on-missing", stdout=force_out)
                laptops.refresh_from_db()
                self.assertEqual(laptops.image.name, "categories/cat-laptop.jpg")
                self.assertIn("attached=8, skipped=0", force_out.getvalue())

    def test_seed_category_images_bootstraps_empty_database(self):
        import tempfile
        from io import StringIO
        from django.test import override_settings

        Category.objects.all().delete()
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                out = StringIO()
                call_command("seed_category_images", "--fail-on-missing", stdout=out)
                self.assertIn("attached=8, skipped=0", out.getvalue())
                self.assertEqual(
                    Category.objects.filter(is_shortcut=True).exclude(image="").count(),
                    8,
                )


