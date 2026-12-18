import json
from decimal import Decimal
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from catalog.models import Brand, Category, Product, ProductImage
from inventory.models import Inventory
from promotions.models import Banner

DEFAULT_FRONTEND_IMAGES_DIR = Path(
    r"e:\Auroratech\dukatech-main\dukatech-main\public\images"
)
SEED_JSON_PATH = Path(__file__).resolve().parent / "products_seed.json"


class Command(BaseCommand):
    help = "Seed Phase 4 catalog electronics products, gallery images, and inventory."

    def add_arguments(self, parser):
        parser.add_argument(
            "--images-dir",
            default=str(DEFAULT_FRONTEND_IMAGES_DIR),
            help="Path to directory containing frontend image assets.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        images_dir_arg = options["images_dir"]
        images_dir = Path(images_dir_arg)
        if not images_dir.is_dir():
            images_dir = None

        if Category.objects.count() == 0 or Brand.objects.count() == 0:
            call_command("seed_phase3", "--images-dir", images_dir_arg)

        with SEED_JSON_PATH.open("r", encoding="utf-8") as fh:
            products_data = json.load(fh)

        categories_by_slug = {c.slug: c for c in Category.objects.all()}
        brands_by_name = {b.name.lower(): b for b in Brand.objects.all()}

        created_or_updated = 0
        for item in products_data:
            category = categories_by_slug[item["category"]]
            subcategory = categories_by_slug.get(item.get("subcategory"))
            leaf_category = categories_by_slug.get(item.get("leafCategory"))

            brand_name = item["brand"]
            brand = brands_by_name.get(brand_name.lower())
            if not brand:
                brand, _ = Brand.objects.get_or_create(
                    slug=slugify(brand_name),
                    defaults={"name": brand_name, "is_active": True},
                )
                brands_by_name[brand_name.lower()] = brand

            previous_price = (
                Decimal(str(item["previousPrice"]))
                if item.get("previousPrice") is not None
                else None
            )

            product, _ = Product.objects.update_or_create(
                sku=item["sku"],
                defaults={
                    "category": category,
                    "subcategory": subcategory,
                    "leaf_category": leaf_category,
                    "brand": brand,
                    "name": item["name"],
                    "slug": item["slug"],
                    "model_number": item.get("model", ""),
                    "price": Decimal(str(item["price"])),
                    "previous_price": previous_price,
                    "short_description": item.get("shortDescription", ""),
                    "full_description": item.get("fullDescription", ""),
                    "specs": item.get("specs", {}),
                    "highlights": item.get("highlights", []),
                    "is_new": bool(item.get("isNew", False)),
                    "is_popular": bool(item.get("isPopular", False)),
                    "is_bestseller": bool(item.get("isBestseller", False)),
                    "rating": Decimal(str(item.get("rating", 0))),
                    "review_count": int(item.get("reviewCount", 0)),
                    "is_active": True,
                },
            )

            Inventory.objects.get_or_create(
                product=product,
                defaults={
                    "quantity_on_hand": 20,
                    "reserved_quantity": 0,
                    "low_stock_threshold": 5,
                },
            )

            self._sync_gallery(product, item, images_dir)
            created_or_updated += 1

        # Link hero banners to their target products when available
        products_by_slug = {p.slug: p for p in Product.objects.all()}
        for banner in Banner.objects.filter(cta_url__startswith="/product/"):
            target_slug = banner.cta_url.removeprefix("/product/").strip("/")
            linked = products_by_slug.get(target_slug)
            if linked and banner.linked_product_id != linked.id:
                banner.linked_product = linked
                banner.save(update_fields=["linked_product", "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created_or_updated} products with gallery images and inventory."
            )
        )

    def _sync_gallery(self, product, item, images_dir):
        if product.images.exists() or not images_dir:
            return
        raw_paths = item.get("gallery") or ([item["image"]] if item.get("image") else [])
        primary_rel = item.get("image", "")
        for idx, rel_path in enumerate(raw_paths):
            filename = Path(rel_path).name
            source_path = images_dir / filename
            if not source_path.is_file():
                continue
            img_obj = ProductImage(
                product=product,
                alt_text=product.name[:255],
                is_primary=(rel_path == primary_rel or idx == 0),
                sort_order=idx,
            )
            img_obj.image.save(
                f"{product.slug}-{idx}-{filename}",
                ContentFile(source_path.read_bytes()),
                save=True,
            )
