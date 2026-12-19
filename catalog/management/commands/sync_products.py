import json
import logging
import os
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.text import slugify

from catalog.models import Brand, Category, Product, ProductImage
from inventory.models import Inventory
from promotions.models import Banner

logger = logging.getLogger(__name__)

DEFAULT_SEED_JSON_PATH = Path(__file__).resolve().parent / "products_seed.json"
DEFAULT_DEV_IMAGES_DIR = Path(
    r"e:\Auroratech\dukatech-main\dukatech-main\public\images"
)


def _parse_optional_uuid(raw_value):
    """Return UUID instance if raw_value is a valid UUID string, else None."""
    if not raw_value:
        return None
    try:
        return uuid.UUID(str(raw_value).strip())
    except (ValueError, TypeError, AttributeError):
        return None


def _parse_decimal(raw_value, field_name, *, allow_none=False):
    """Parse monetary/numeric fields strictly as Decimal."""
    if raw_value is None or raw_value == "":
        if allow_none:
            return None
        raise ValueError(f"Missing required decimal field '{field_name}'.")
    try:
        value = Decimal(str(raw_value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid decimal value for '{field_name}': {raw_value!r}") from exc
    if value < Decimal("0.00"):
        raise ValueError(f"Field '{field_name}' cannot be negative: {value}.")
    return value


def _resolve_images_dir(explicit_dir):
    """Resolve an existing product asset directory or return None in headless deploys."""
    candidates = []
    if explicit_dir:
        candidates.append(Path(explicit_dir))
    env_dir = os.environ.get("PRODUCT_IMAGES_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.extend(
        [
            Path(settings.BASE_DIR) / "catalog" / "assets" / "images",
            Path(settings.BASE_DIR) / "media" / "seed_images",
            DEFAULT_DEV_IMAGES_DIR,
        ]
    )
    for path in candidates:
        if path and path.is_dir():
            return path
    return None


class Command(BaseCommand):
    """Idempotent product synchronization command for deployment pipelines."""

    help = (
        "Idempotently sync products from JSON into the database during deployment. "
        "Existing products (matched by SKU, slug, or UUID) are skipped without modification."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            default=os.environ.get("PRODUCT_SYNC_FILE", str(DEFAULT_SEED_JSON_PATH)),
            help="Path to the JSON file containing product records.",
        )
        parser.add_argument(
            "--images-dir",
            default="",
            help="Optional directory containing local product image files.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate and check duplicates without writing changes to the database.",
        )
        parser.add_argument(
            "--fail-on-error",
            action="store_true",
            help="Exit with a non-zero CommandError if any product fails to sync.",
        )

    def handle(self, *args, **options):
        seed_path = Path(options["file"])
        dry_run = bool(options["dry_run"])
        fail_on_error = bool(options["fail_on_error"])
        images_dir = _resolve_images_dir(options.get("images_dir"))

        products_data = self._load_seed_payload(seed_path)

        if not dry_run:
            self._ensure_catalog_prerequisites(options.get("images_dir") or "")

        categories_by_slug = {c.slug: c for c in Category.objects.all()}
        brands_by_key = {b.name.lower(): b for b in Brand.objects.all()}

        if images_dir:
            logger.info("Using product images directory: %s", images_dir)
        else:
            logger.info(
                "No local product images directory found; syncing product metadata without copying local files."
            )

        inserted_count = 0
        skipped_count = 0
        failures = []
        seen_skus = set()
        seen_slugs = set()

        for index, raw_item in enumerate(products_data, start=1):
            sku = str(raw_item.get("sku") or "").strip() if isinstance(raw_item, dict) else ""
            slug = str(raw_item.get("slug") or "").strip() if isinstance(raw_item, dict) else ""

            try:
                if not isinstance(raw_item, dict):
                    raise ValueError("Product entry must be a JSON object.")

                existing = self._find_existing_product(raw_item)
                if existing is not None or (sku and sku in seen_skus) or (slug and slug in seen_slugs):
                    skipped_count += 1
                    logger.info(
                        "Skipping existing product [%d/%d]: sku=%s slug=%s%s",
                        index,
                        len(products_data),
                        existing.sku if existing else sku,
                        existing.slug if existing else slug,
                        f" id={existing.id}" if existing else " (duplicate in batch)",
                    )
                    continue

                if dry_run:
                    self._validate_new_product_payload(raw_item, categories_by_slug)
                    if sku:
                        seen_skus.add(sku)
                    if slug:
                        seen_slugs.add(slug)
                    inserted_count += 1
                    logger.info(
                        "[DRY-RUN] Would insert product [%d/%d]: sku=%s slug=%s",
                        index,
                        len(products_data),
                        sku,
                        slug,
                    )
                    continue

                with transaction.atomic():
                    product = self._insert_new_product(
                        item=raw_item,
                        categories_by_slug=categories_by_slug,
                        brands_by_key=brands_by_key,
                        images_dir=images_dir,
                    )
                brands_by_key[product.brand.name.lower()] = product.brand
                if product.sku:
                    seen_skus.add(product.sku)
                if product.slug:
                    seen_slugs.add(product.slug)
                inserted_count += 1
                logger.info(
                    "Inserted new product [%d/%d]: sku=%s slug=%s id=%s",
                    index,
                    len(products_data),
                    product.sku,
                    product.slug,
                    product.id,
                )
            except (ValueError, KeyError, IntegrityError, Exception) as exc:
                error_msg = (
                    f"Failed product [{index}/{len(products_data)}] "
                    f"(sku={sku or 'N/A'}, slug={slug or 'N/A'}): {exc}"
                )
                logger.exception(error_msg)
                self.stderr.write(self.style.ERROR(error_msg))
                failures.append(error_msg)

        if not dry_run and inserted_count > 0:
            self._link_unlinked_banners()

        summary = (
            f"Product sync summary ({'DRY-RUN' if dry_run else 'LIVE'}): "
            f"total={len(products_data)}, inserted={inserted_count}, "
            f"skipped={skipped_count}, failed={len(failures)}"
        )
        logger.info(summary)
        self.stdout.write(
            self.style.SUCCESS(summary) if not failures else self.style.WARNING(summary)
        )

        if failures and fail_on_error:
            raise CommandError(
                f"Product sync completed with {len(failures)} error(s). Check logs above for details."
            )

    def _load_seed_payload(self, seed_path: Path):
        if not seed_path.is_file():
            msg = f"Product sync file not found: {seed_path}"
            logger.error(msg)
            raise CommandError(msg)
        try:
            with seed_path.open("r", encoding="utf-8") as fh:
                payload = json.load(fh)
        except json.JSONDecodeError as exc:
            msg = f"Invalid JSON in product sync file {seed_path}: {exc}"
            logger.error(msg)
            raise CommandError(msg) from exc
        except OSError as exc:
            msg = f"Could not read product sync file {seed_path}: {exc}"
            logger.error(msg)
            raise CommandError(msg) from exc

        if not isinstance(payload, list):
            msg = f"Expected a JSON array of products in {seed_path}."
            logger.error(msg)
            raise CommandError(msg)

        return payload

    def _ensure_catalog_prerequisites(self, images_dir_arg: str):
        """Bootstrap categories and brands once on an empty DB without touching existing rows."""
        if Category.objects.exists() and Brand.objects.exists():
            return
        logger.info(
            "Categories or brands missing on target database; running seed_phase3 prerequisites."
        )
        cmd_args = ["seed_phase3"]
        if images_dir_arg:
            cmd_args.extend(["--images-dir", images_dir_arg])
        else:
            resolved = _resolve_images_dir("")
            cmd_args.extend(["--images-dir", str(resolved) if resolved else "__nonexistent__"])
        call_command(*cmd_args)

    def _find_existing_product(self, item: dict):
        """Check whether product already exists by UUID, SKU, or slug."""
        sku = str(item.get("sku") or "").strip()
        slug = str(item.get("slug") or "").strip()
        parsed_uuid = _parse_optional_uuid(item.get("id"))

        query = Q()
        if sku:
            query |= Q(sku=sku)
        if slug:
            query |= Q(slug=slug)
        if parsed_uuid is not None:
            query |= Q(pk=parsed_uuid)

        if not query:
            return None
        return Product.objects.filter(query).only("id", "sku", "slug").first()

    def _validate_new_product_payload(self, item: dict, categories_by_slug: dict):
        """Validate required fields before creating a product."""
        for required_field in ("sku", "slug", "name", "brand", "category"):
            if not str(item.get(required_field) or "").strip():
                raise ValueError(f"Missing required field '{required_field}'.")

        _parse_decimal(item.get("price"), "price", allow_none=False)
        _parse_decimal(item.get("previousPrice"), "previousPrice", allow_none=True)

        category_slug = str(item["category"]).strip()
        if category_slug not in categories_by_slug:
            raise ValueError(f"Unknown category slug '{category_slug}'.")

    def _insert_new_product(
        self,
        *,
        item: dict,
        categories_by_slug: dict,
        brands_by_key: dict,
        images_dir,
    ) -> Product:
        self._validate_new_product_payload(item, categories_by_slug)

        category = categories_by_slug[str(item["category"]).strip()]
        subcategory = categories_by_slug.get(str(item.get("subcategory") or "").strip())
        leaf_category = categories_by_slug.get(str(item.get("leafCategory") or "").strip())

        brand_name = str(item["brand"]).strip()
        brand = brands_by_key.get(brand_name.lower())
        if brand is None:
            brand, _ = Brand.objects.get_or_create(
                slug=slugify(brand_name),
                defaults={"name": brand_name, "is_active": True},
            )

        create_kwargs = {
            "category": category,
            "subcategory": subcategory,
            "leaf_category": leaf_category,
            "brand": brand,
            "name": str(item["name"]).strip(),
            "slug": str(item["slug"]).strip(),
            "sku": str(item["sku"]).strip(),
            "model_number": str(item.get("model") or item.get("model_number") or "").strip(),
            "price": _parse_decimal(item.get("price"), "price"),
            "previous_price": _parse_decimal(
                item.get("previousPrice"), "previousPrice", allow_none=True
            ),
            "short_description": str(item.get("shortDescription") or ""),
            "full_description": str(item.get("fullDescription") or ""),
            "specs": item.get("specs") if isinstance(item.get("specs"), dict) else {},
            "highlights": item.get("highlights") if isinstance(item.get("highlights"), list) else [],
            "is_new": bool(item.get("isNew", False)),
            "is_popular": bool(item.get("isPopular", False)),
            "is_bestseller": bool(item.get("isBestseller", False)),
            "rating": Decimal(str(item.get("rating") or 0)),
            "review_count": int(item.get("reviewCount") or 0),
            "is_active": bool(item.get("isActive", True)),
        }

        parsed_uuid = _parse_optional_uuid(item.get("id"))
        if parsed_uuid is not None:
            create_kwargs["id"] = parsed_uuid

        product = Product.objects.create(**create_kwargs)

        default_qty = 0 if str(item.get("stockStatus") or "").lower() == "out of stock" else 20
        qty_on_hand = int(item.get("quantityOnHand", default_qty))
        Inventory.objects.get_or_create(
            product=product,
            defaults={
                "quantity_on_hand": max(0, qty_on_hand),
                "reserved_quantity": 0,
                "low_stock_threshold": int(item.get("lowStockThreshold", 5)),
            },
        )

        self._attach_gallery_images(product=product, item=item, images_dir=images_dir)
        return product

    def _attach_gallery_images(self, *, product: Product, item: dict, images_dir):
        if not images_dir:
            return
        raw_paths = item.get("gallery") or ([item["image"]] if item.get("image") else [])
        primary_rel = item.get("image", "")
        for idx, rel_path in enumerate(raw_paths):
            filename = Path(str(rel_path)).name
            source_path = images_dir / filename
            if not source_path.is_file():
                logger.warning(
                    "Image file missing for product sku=%s: %s",
                    product.sku,
                    source_path,
                )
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

    def _link_unlinked_banners(self):
        products_by_slug = {p.slug: p for p in Product.objects.all()}
        for banner in Banner.objects.filter(
            cta_url__startswith="/product/", linked_product__isnull=True
        ):
            target_slug = banner.cta_url.removeprefix("/product/").strip("/")
            linked = products_by_slug.get(target_slug)
            if linked:
                banner.linked_product = linked
                banner.save(update_fields=["linked_product", "updated_at"])
