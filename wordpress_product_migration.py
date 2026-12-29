#!/usr/bin/env python3
"""
Idempotent WordPress / WooCommerce -> Paceven Django catalog migration script.

Connects to the legacy WordPress/WooCommerce site, fetches all categories,
brands, tags, products, variations, and original-quality images via the
WooCommerce REST API (wc/v3), maps them onto Paceven's Django models, and
safely inserts new records or updates changed records without creating
duplicates.

Environment variables (read from process env or backend .env):
  WP_BASE_URL           Base WordPress URL (e.g. https://.../website_96e29514)
  WC_CONSUMER_KEY       Optional WooCommerce REST API consumer key
  WC_CONSUMER_SECRET    Optional WooCommerce REST API consumer secret
  WP_USERNAME           WordPress admin username/email (used with app or login password)
  WP_APP_PASSWORD       Optional WordPress Application Password
  WP_PASSWORD           WordPress login password (used for cookie + REST nonce auth)
  WP_MIGRATION_LOCK_FILE  Optional custom lockfile path
  WP_MIGRATION_LOG_FILE   Optional custom log file path
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import http.cookiejar
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from io import BytesIO
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

# Ensure Django project root is importable when executed as a standalone script.
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core.files.base import ContentFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.db.models import Q  # noqa: E402
from django.utils.text import slugify  # noqa: E402
from PIL import Image, UnidentifiedImageError  # noqa: E402

from catalog.models import (  # noqa: E402
    Brand,
    Category,
    Product,
    ProductImage,
    ProductVariant,
)
from inventory.models import Inventory  # noqa: E402

DEFAULT_WP_BASE_URL = "https://xig.wfv.mybluehost.me/website_96e29514"
DEFAULT_LOG_PATH = BASE_DIR / "logs" / "wordpress_migration.log"
DEFAULT_LOCK_PATH = BASE_DIR / "locks" / "wordpress_migration.lock"
DEFAULT_EXPORT_PATH = BASE_DIR / "logs" / "wp_catalog_export.json"

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class _HTMLContentExtractor(HTMLParser):
    """Extract clean readable text and <li> bullet items from WooCommerce HTML."""

    _BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.list_items: list[str] = []
        self._in_li = False
        self._li_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag_l = tag.lower()
        if tag_l == "li":
            self._in_li = True
            self._li_buf = []
        if tag_l in self._BLOCK_TAGS and self.text_parts:
            if not self.text_parts[-1].endswith("\n"):
                self.text_parts.append("\n")

    def handle_endtag(self, tag):
        tag_l = tag.lower()
        if tag_l == "li" and self._in_li:
            item_text = re.sub(r"\s+", " ", "".join(self._li_buf)).strip()
            if item_text:
                self.list_items.append(item_text)
            self._in_li = False
            self._li_buf = []
        if tag_l in self._BLOCK_TAGS and self.text_parts:
            if not self.text_parts[-1].endswith("\n"):
                self.text_parts.append("\n")

    def handle_data(self, data):
        cleaned = data.replace("\xa0", " ")
        self.text_parts.append(cleaned)
        if self._in_li:
            self._li_buf.append(cleaned)

    def get_plain_text(self) -> str:
        raw = "".join(self.text_parts)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        collapsed: list[str] = []
        for line in lines:
            if line:
                collapsed.append(line)
            elif collapsed and collapsed[-1] != "":
                collapsed.append("")
        return "\n".join(collapsed).strip()


def extract_html_content(raw_html: str) -> tuple[str, list[str]]:
    """Convert WooCommerce HTML fragments into clean text and unique list bullets."""
    if not raw_html:
        return "", []
    parser = _HTMLContentExtractor()
    parser.feed(raw_html)
    parser.close()
    seen: set[str] = set()
    unique_items: list[str] = []
    for item in parser.list_items:
        if item not in seen:
            seen.add(item)
            unique_items.append(item)
    return parser.get_plain_text(), unique_items


def clean_text(raw: Any, max_len: int | None = None) -> str:
    """Decode HTML entities and normalize whitespace cleanly."""
    text = html.unescape(str(raw or "")).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if max_len is not None and len(text) > max_len:
        return text[:max_len].rstrip()
    return text


def parse_decimal(raw: Any, default: Decimal | None = Decimal("0.00")) -> Decimal | None:
    """Parse WooCommerce price/rating strings safely as Decimal."""
    text = str(raw or "").strip()
    if not text:
        return default
    # Strip currency symbols or commas if present.
    normalized = re.sub(r"[^0-9.\-]", "", text)
    if not normalized:
        return default
    try:
        value = Decimal(normalized)
    except (InvalidOperation, ValueError):
        return default
    if value < Decimal("0.00"):
        return default
    return value.quantize(Decimal("0.01"))


def canonical_hash(payload: Any) -> str:
    """Return deterministic SHA-256 hex digest for change detection."""
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def safe_filename_from_url(url: str, fallback_stem: str = "image") -> str:
    """Derive a clean safe filename from an image URL."""
    parsed = urllib.parse.urlparse(url or "")
    raw_name = Path(urllib.parse.unquote(parsed.path)).name or f"{fallback_stem}.jpg"
    stem = slugify(Path(raw_name).stem) or fallback_stem
    ext = Path(raw_name).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}:
        ext = ".jpg"
    return f"{stem[:80]}{ext}"


def validate_image_bytes(raw_bytes: bytes) -> bool:
    """Verify downloaded bytes represent a real non-empty image via Pillow."""
    if not raw_bytes or len(raw_bytes) < 64:
        return False
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
        return True
    except (UnidentifiedImageError, OSError, ValueError):
        return False


class MigrationLock:
    """Cross-platform non-blocking file lock preventing concurrent migration runs."""

    def __init__(self, lock_path: Path, wait: bool = False):
        self.lock_path = Path(lock_path)
        self.wait = wait
        self._fh = None

    def __enter__(self):
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.lock_path.open("a+b")
        try:
            self._acquire()
        except OSError as exc:
            self._fh.close()
            self._fh = None
            raise RuntimeError(
                f"Another WordPress migration process is currently running (lock: {self.lock_path})."
            ) from exc

        self._fh.seek(0)
        self._fh.truncate()
        self._fh.write(f"pid={os.getpid()} started={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n".encode())
        self._fh.flush()
        return self

    def _acquire(self):
        if os.name == "nt":
            import msvcrt

            mode = msvcrt.LK_LOCK if self.wait else msvcrt.LK_NBLCK
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), mode, 1)
        else:
            import fcntl

            flags = fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB)
            fcntl.flock(self._fh.fileno(), flags)

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None


@dataclass
class MigrationStats:
    """Structured migration counters and failure tracking."""

    categories_discovered: int = 0
    categories_inserted: int = 0
    categories_updated: int = 0
    categories_skipped: int = 0
    categories_failed: int = 0

    brands_discovered: int = 0
    brands_inserted: int = 0
    brands_updated: int = 0

    products_discovered: int = 0
    products_inserted: int = 0
    products_updated: int = 0
    products_skipped: int = 0
    products_failed: int = 0

    product_images_downloaded: int = 0
    category_images_downloaded: int = 0
    brand_images_downloaded: int = 0
    images_reused: int = 0
    images_failed: int = 0

    errors: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    @property
    def total_skipped(self) -> int:
        return self.categories_skipped + self.products_skipped

    @property
    def total_failed(self) -> int:
        return self.categories_failed + self.products_failed

    def to_summary_text(self, dry_run: bool = False) -> str:
        mode = "DRY-RUN" if dry_run else "LIVE"
        lines = [
            f"=== WordPress Migration Summary ({mode}) ===",
            f"Total categories discovered : {self.categories_discovered}",
            f"New categories imported     : {self.categories_inserted}",
            f"Existing categories updated : {self.categories_updated}",
            f"Total products discovered   : {self.products_discovered}",
            f"New products imported       : {self.products_inserted}",
            f"Existing products updated   : {self.products_updated}",
            f"Brands synced (new/updated) : {self.brands_inserted} / {self.brands_updated} (of {self.brands_discovered})",
            f"Product images downloaded   : {self.product_images_downloaded}",
            f"Category images downloaded  : {self.category_images_downloaded}",
            f"Images reused (deduplicated): {self.images_reused}",
            f"Skipped records (cat+prod)  : {self.total_skipped} ({self.categories_skipped} categories, {self.products_skipped} products)",
            f"Failed records              : {self.total_failed} ({self.categories_failed} categories, {self.products_failed} products, {self.images_failed} image warnings)",
            f"Migration execution time    : {self.duration_seconds:.2f}s",
        ]
        return "\n".join(lines)


class WordPressWooClient:
    """HTTP client supporting WooCommerce API keys, WP App Passwords, or WP Admin Cookie+Nonce auth."""

    def __init__(
        self,
        *,
        base_url: str,
        wc_key: str = "",
        wc_secret: str = "",
        username: str = "",
        app_password: str = "",
        password: str = "",
        timeout: int = 30,
        logger: logging.Logger,
    ):
        self.base_url = base_url.rstrip("/")
        self.wc_key = wc_key.strip()
        self.wc_secret = wc_secret.strip()
        self.username = username.strip()
        self.app_password = app_password.strip()
        self.password = password
        self.timeout = timeout
        self.logger = logger

        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookie_jar))
        self._auth_mode: str = ""
        self._rest_nonce: str = ""
        self._image_cache: dict[str, bytes] = {}
        self._image_cache_lock = threading.Lock()

    def authenticate(self) -> str:
        """Select and verify the strongest available authentication mechanism."""
        if self.wc_key and self.wc_secret:
            self._auth_mode = "wc_keys"
            self.logger.info("Using WooCommerce REST API Consumer Key/Secret authentication.")
            self._verify_rest_access()
            return self._auth_mode

        if self.username and self.app_password:
            self._auth_mode = "wp_app_password"
            self.logger.info("Using WordPress Application Password authentication.")
            self._verify_rest_access()
            return self._auth_mode

        if self.username and self.password:
            self._auth_mode = "cookie_nonce"
            self.logger.info("Authenticating via WordPress wp-login.php session + REST nonce.")
            self._login_with_cookies()
            self._verify_rest_access()
            return self._auth_mode

        raise RuntimeError(
            "Missing WordPress credentials. Provide WC_CONSUMER_KEY/WC_CONSUMER_SECRET, "
            "WP_USERNAME/WP_APP_PASSWORD, or WP_USERNAME/WP_PASSWORD in environment variables."
        )

    def _login_with_cookies(self):
        # 1. Fetch wp-login.php so WordPress sets wordpress_test_cookie.
        login_url = f"{self.base_url}/wp-login.php"
        self._open_with_retry(urllib.request.Request(login_url, headers=BROWSER_HEADERS))

        # 2. Submit credentials.
        payload = urllib.parse.urlencode(
            {
                "log": self.username,
                "pwd": self.password,
                "wp-submit": "Log In",
                "redirect_to": f"{self.base_url}/wp-admin/",
                "testcookie": "1",
            }
        ).encode("utf-8")
        post_headers = {
            **BROWSER_HEADERS,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": login_url,
        }
        req = urllib.request.Request(login_url, data=payload, headers=post_headers)
        resp_url, body = self._open_with_retry(req)
        decoded = body.decode("utf-8", "replace")
        if "login_error" in decoded or ("wp-login.php" in resp_url and "wp-admin" not in resp_url):
            raise RuntimeError(
                "WordPress admin login failed. Verify WP_USERNAME and WP_PASSWORD."
            )

        # 3. Acquire fresh REST API nonce.
        nonce_url = f"{self.base_url}/wp-admin/admin-ajax.php?action=rest-nonce"
        _, nonce_raw = self._open_with_retry(urllib.request.Request(nonce_url, headers=BROWSER_HEADERS))
        nonce = nonce_raw.decode("utf-8", "replace").strip()
        if not nonce or nonce == "0":
            raise RuntimeError("Logged into WordPress, but failed to acquire a valid WP REST nonce.")
        self._rest_nonce = nonce

    def _build_api_headers(self) -> dict[str, str]:
        headers = {**BROWSER_HEADERS, "Accept": "application/json"}
        if self._auth_mode == "wc_keys":
            token = base64.b64encode(f"{self.wc_key}:{self.wc_secret}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        elif self._auth_mode == "wp_app_password":
            token = base64.b64encode(f"{self.username}:{self.app_password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        elif self._auth_mode == "cookie_nonce":
            headers["X-WP-Nonce"] = self._rest_nonce
        return headers

    def _verify_rest_access(self):
        data, _ = self.get_json("/wp-json/wc/v3/products/categories", {"per_page": 1, "page": 1})
        if not isinstance(data, list):
            raise RuntimeError("Unexpected response verifying WooCommerce REST API /wc/v3 access.")

    def _open_with_retry(
        self,
        req: urllib.request.Request,
        *,
        retries: int = 3,
        use_cookie_opener: bool = True,
    ) -> tuple[str, bytes]:
        last_exc: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                open_fn = self.opener.open if use_cookie_opener else urllib.request.urlopen
                with open_fn(req, timeout=self.timeout) as resp:
                    return resp.geturl(), resp.read()
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in (401, 403) and self._auth_mode == "cookie_nonce" and attempt == 1:
                    if "/wp-json/" in req.full_url:
                        self.logger.warning("REST nonce rejected (%s); refreshing WordPress session.", exc.code)
                        self._login_with_cookies()
                        req.headers["X-WP-Nonce"] = self._rest_nonce
                        continue
                if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                    wait_s = min(8, 1.5 * attempt)
                    self.logger.warning("HTTP %s for %s; retrying in %.1fs...", exc.code, req.full_url, wait_s)
                    time.sleep(wait_s)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt < retries:
                    wait_s = min(8, 1.5 * attempt)
                    self.logger.warning("Network error for %s (%s); retrying in %.1fs...", req.full_url, exc, wait_s)
                    time.sleep(wait_s)
                    continue
                raise
        raise RuntimeError(f"Request failed after {retries} attempts: {last_exc}")

    def get_json(self, endpoint: str, params: dict[str, Any] | None = None) -> tuple[Any, dict[str, str]]:
        """Perform an authenticated GET request against the WordPress/WooCommerce REST API."""
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        url = f"{self.base_url}{endpoint}{query}"
        for attempt in range(1, 4):
            req = urllib.request.Request(url, headers=self._build_api_headers())
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                    payload = json.loads(resp.read().decode("utf-8"))
                    return payload, resp_headers
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403) and self._auth_mode == "cookie_nonce" and attempt == 1:
                    self._login_with_cookies()
                    continue
                if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(1.5 * attempt)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < 3:
                    time.sleep(1.5 * attempt)
                    continue
                raise RuntimeError(f"Failed REST GET {url}: {exc}") from exc
        raise RuntimeError(f"Failed REST GET {url}")

    def fetch_all_paginated(
        self,
        endpoint: str,
        *,
        extra_params: dict[str, Any] | None = None,
        per_page: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch every page of a paginated WooCommerce REST collection."""
        all_rows: list[dict[str, Any]] = []
        page = 1
        while True:
            params = {"per_page": per_page, "page": page}
            if extra_params:
                params.update(extra_params)
            batch, headers = self.get_json(endpoint, params)
            if not isinstance(batch, list):
                break
            all_rows.extend(batch)
            total_pages = int(headers.get("x-wp-totalpages") or 1)
            self.logger.debug("Fetched %s page %d/%d (%d records)", endpoint, page, total_pages, len(batch))
            if page >= total_pages or not batch:
                break
            page += 1
        return all_rows

    def download_image(self, url: str) -> bytes:
        """Download an image at original quality with in-memory deduplication & validation."""
        if not url:
            raise ValueError("Empty image URL")
        with self._image_cache_lock:
            cached = self._image_cache.get(url)
        if cached is not None:
            return cached

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": BROWSER_HEADERS["User-Agent"],
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                "Accept-Language": BROWSER_HEADERS["Accept-Language"],
            },
        )
        try:
            _, raw = self._open_with_retry(req, retries=3, use_cookie_opener=False)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                _, raw = self._open_with_retry(req, retries=2, use_cookie_opener=True)
            else:
                raise

        if not validate_image_bytes(raw):
            raise ValueError(f"Downloaded payload from {url} is not a valid image.")

        with self._image_cache_lock:
            self._image_cache[url] = raw
        return raw


def order_wp_categories(wp_categories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Topologically sort WooCommerce categories so parents always precede children."""
    by_id = {int(c["id"]): c for c in wp_categories if c.get("id") is not None}
    depth_cache: dict[int, int] = {}

    def get_depth(cat_id: int) -> int:
        if cat_id in depth_cache:
            return depth_cache[cat_id]
        depth = 0
        seen: set[int] = set()
        curr_id = cat_id
        while curr_id in by_id and curr_id not in seen:
            seen.add(curr_id)
            parent_id = int(by_id[curr_id].get("parent") or 0)
            if not parent_id or parent_id not in by_id:
                break
            depth += 1
            curr_id = parent_id
        depth_cache[cat_id] = depth
        return depth

    return sorted(
        wp_categories,
        key=lambda c: (get_depth(int(c["id"])), int(c.get("menu_order") or 0), int(c["id"])),
    )


def allocate_unique_slug(model_cls, base_slug: str, wp_id: int, max_length: int, exclude_pk=None) -> str:
    """Return a unique slug within max_length without colliding with another DB row."""
    cleaned = slugify(base_slug)[:max_length].strip("-") or f"wp-{wp_id}"
    qs = model_cls.objects.filter(slug=cleaned)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if not qs.exists():
        return cleaned

    suffix = f"-wp-{wp_id}"
    candidate = f"{cleaned[: max_length - len(suffix)].rstrip('-')}{suffix}"
    counter = 1
    while True:
        check_qs = model_cls.objects.filter(slug=candidate)
        if exclude_pk is not None:
            check_qs = check_qs.exclude(pk=exclude_pk)
        if not check_qs.exists():
            return candidate
        counter += 1
        alt_suffix = f"-wp-{wp_id}-{counter}"
        candidate = f"{cleaned[: max_length - len(alt_suffix)].rstrip('-')}{alt_suffix}"


def allocate_unique_sku(base_sku: str, wp_id: int, exclude_pk=None) -> str:
    """Return a unique SKU within 64 chars, generating WP-<id> when WordPress SKU is blank."""
    raw_sku = clean_text(base_sku, max_len=64)
    candidate = raw_sku or f"WP-{wp_id}"
    qs = Product.objects.filter(sku=candidate)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if not qs.exists():
        return candidate

    suffix = f"-WP{wp_id}"
    trimmed = candidate[: 64 - len(suffix)]
    alt = f"{trimmed}{suffix}"
    counter = 1
    while Product.objects.filter(sku=alt).exclude(pk=exclude_pk).exists():
        counter += 1
        c_suffix = f"-WP{wp_id}-{counter}"
        alt = f"{candidate[: 64 - len(c_suffix)]}{c_suffix}"
    return alt


class WordPressCatalogMigrator:
    """Orchestrates idempotent extraction, transformation, image sync, and DB upsert."""

    def __init__(
        self,
        *,
        client: WordPressWooClient,
        logger: logging.Logger,
        dry_run: bool = False,
        skip_images: bool = False,
        limit: int | None = None,
        export_path: Path | None = DEFAULT_EXPORT_PATH,
    ):
        self.client = client
        self.logger = logger
        self.dry_run = dry_run
        self.skip_images = skip_images
        self.limit = limit
        self.export_path = export_path
        self.stats = MigrationStats()

        self._wp_cat_map: dict[int, Category] = {}
        self._brands_by_slug: dict[str, Brand] = {}
        self._brands_by_lower_name: dict[str, Brand] = {}
        self._brands_by_wp_id: dict[int, Brand] = {}

    def run(self) -> MigrationStats:
        start = time.monotonic()
        self.logger.info("Authenticating with WordPress (%s)...", self.client.base_url)
        self.client.authenticate()

        self.logger.info("Fetching WooCommerce categories, brands, and products...")
        wp_categories = self.client.fetch_all_paginated("/wp-json/wc/v3/products/categories")
        wp_brands = self._fetch_optional_brands()
        wp_products = self.client.fetch_all_paginated(
            "/wp-json/wc/v3/products",
            extra_params={"status": "any"},
        )
        if self.limit is not None and self.limit > 0:
            wp_products = wp_products[: self.limit]

        self.stats.categories_discovered = len(wp_categories)
        self.stats.brands_discovered = len(wp_brands)
        self.stats.products_discovered = len(wp_products)

        self.logger.info(
            "Discovered %d categories, %d brands, %d products on WordPress.",
            len(wp_categories),
            len(wp_brands),
            len(wp_products),
        )

        # Fetch variations for variable products (if any).
        variations_by_product: dict[int, list[dict[str, Any]]] = {}
        for prod in wp_products:
            if prod.get("type") == "variable" and prod.get("variations"):
                try:
                    vars_list = self.client.fetch_all_paginated(
                        f"/wp-json/wc/v3/products/{prod['id']}/variations"
                    )
                    variations_by_product[int(prod["id"])] = vars_list
                except Exception as exc:
                    self.logger.warning(
                        "Failed fetching variations for wp_id=%s: %s", prod.get("id"), exc
                    )

        if self.export_path and not self.dry_run:
            self._write_export_snapshot(wp_categories, wp_brands, wp_products, variations_by_product)

        self._load_brand_caches()
        self._sync_brands(wp_brands)
        self._sync_categories(wp_categories)
        self._sync_products(wp_products, variations_by_product)

        self.stats.duration_seconds = time.monotonic() - start
        return self.stats

    def _fetch_optional_brands(self) -> list[dict[str, Any]]:
        try:
            return self.client.fetch_all_paginated("/wp-json/wc/v3/products/brands")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.logger.info("WooCommerce /products/brands endpoint not enabled; inferring from products.")
                return []
            raise

    def _write_export_snapshot(
        self,
        wp_categories: list[dict[str, Any]],
        wp_brands: list[dict[str, Any]],
        wp_products: list[dict[str, Any]],
        variations_by_product: dict[int, list[dict[str, Any]]],
    ):
        try:
            self.export_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "source_url": self.client.base_url,
                "counts": {
                    "categories": len(wp_categories),
                    "brands": len(wp_brands),
                    "products": len(wp_products),
                },
                "categories": wp_categories,
                "brands": wp_brands,
                "products": wp_products,
                "variations": variations_by_product,
            }
            self.export_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self.logger.info("Saved raw WordPress catalog snapshot to %s", self.export_path)
        except OSError as exc:
            self.logger.warning("Could not write export snapshot %s: %s", self.export_path, exc)

    def _load_brand_caches(self):
        for b in Brand.objects.all():
            self._brands_by_slug[b.slug] = b
            self._brands_by_lower_name[b.name.lower()] = b
            if b.wp_id is not None:
                self._brands_by_wp_id[b.wp_id] = b

    def _sync_brands(self, wp_brands: list[dict[str, Any]]):
        for raw_brand in wp_brands:
            wp_id = int(raw_brand["id"])
            name = clean_text(raw_brand.get("name"), max_len=120)
            if not name:
                continue
            slug = slugify(raw_brand.get("slug") or name)[:130] or f"wp-brand-{wp_id}"

            brand = (
                self._brands_by_wp_id.get(wp_id)
                or self._brands_by_slug.get(slug)
                or self._brands_by_lower_name.get(name.lower())
            )

            img_info = raw_brand.get("image") if isinstance(raw_brand.get("image"), dict) else None
            img_url = str(img_info.get("src") or "").strip() if img_info else ""

            if brand is None:
                if self.dry_run:
                    self.stats.brands_inserted += 1
                    continue
                unique_slug = allocate_unique_slug(Brand, slug, wp_id, 130)
                brand = Brand.objects.create(
                    wp_id=wp_id,
                    name=name,
                    slug=unique_slug,
                    is_active=True,
                )
                self._attach_single_field_image(brand, "logo", img_url, f"brand-{unique_slug}", is_brand=True)
                self._brands_by_slug[brand.slug] = brand
                self._brands_by_lower_name[brand.name.lower()] = brand
                self._brands_by_wp_id[wp_id] = brand
                self.stats.brands_inserted += 1
            else:
                changed_fields: list[str] = []
                if brand.wp_id != wp_id:
                    brand.wp_id = wp_id
                    changed_fields.append("wp_id")
                if brand.name != name and not Brand.objects.filter(name=name).exclude(pk=brand.pk).exists():
                    brand.name = name
                    changed_fields.append("name")
                if not self.dry_run and changed_fields:
                    brand.save(update_fields=[*changed_fields, "updated_at"])
                    self.stats.brands_updated += 1
                elif changed_fields:
                    self.stats.brands_updated += 1
                if not self.dry_run and img_url and (not brand.logo or not brand.logo.storage.exists(brand.logo.name)):
                    self._attach_single_field_image(brand, "logo", img_url, f"brand-{brand.slug}", is_brand=True)
                self._brands_by_wp_id[wp_id] = brand
                self._brands_by_lower_name[brand.name.lower()] = brand

    def _sync_categories(self, wp_categories: list[dict[str, Any]]):
        ordered = order_wp_categories(wp_categories)
        for raw_cat in ordered:
            wp_id = int(raw_cat["id"])
            try:
                self._upsert_category(raw_cat)
            except Exception as exc:
                self.stats.categories_failed += 1
                msg = f"Category wp_id={wp_id} ({raw_cat.get('slug')}): {exc}"
                self.logger.exception(msg)
                self.stats.errors.append(msg)

    def _upsert_category(self, raw_cat: dict[str, Any]):
        wp_id = int(raw_cat["id"])
        wp_parent_id = int(raw_cat.get("parent") or 0)
        name = clean_text(raw_cat.get("name"), max_len=150)
        raw_slug = str(raw_cat.get("slug") or slugify(name) or f"wp-cat-{wp_id}").strip()
        desc_text, _ = extract_html_content(raw_cat.get("description") or "")
        description = clean_text(desc_text) if desc_text else ""

        img_info = raw_cat.get("image") if isinstance(raw_cat.get("image"), dict) else None
        wp_img_id = int(img_info["id"]) if img_info and img_info.get("id") else None
        wp_img_url = str(img_info.get("src") or "").strip() if img_info else ""

        parent_obj = self._wp_cat_map.get(wp_parent_id) if wp_parent_id > 0 else None

        existing = Category.objects.filter(wp_id=wp_id).first()
        matched_unlinked_seed = False
        if existing is None:
            candidate = Category.objects.filter(slug=raw_slug, wp_id__isnull=True).first()
            if candidate is not None:
                existing = candidate
                matched_unlinked_seed = True

        wp_meta = {
            "count": int(raw_cat.get("count") or 0),
            "display": str(raw_cat.get("display") or "default"),
            "menu_order": int(raw_cat.get("menu_order") or 0),
            "seed_preserved": bool(
                matched_unlinked_seed or (existing and existing.wp_metadata.get("seed_preserved"))
            ),
        }

        if existing is None:
            if self.dry_run:
                self.stats.categories_inserted += 1
                self._wp_cat_map[wp_id] = Category(name=name, slug=raw_slug, parent=parent_obj, wp_id=wp_id)
                return

            unique_slug = allocate_unique_slug(Category, raw_slug, wp_id, 160)
            with transaction.atomic():
                cat = Category.objects.create(
                    parent=parent_obj,
                    name=name,
                    slug=unique_slug,
                    description=description,
                    sort_order=int(raw_cat.get("menu_order") or 0),
                    is_active=True,
                    wp_id=wp_id,
                    wp_parent_id=wp_parent_id or None,
                    wp_image_id=wp_img_id,
                    wp_image_url=wp_img_url[:500],
                    wp_metadata=wp_meta,
                )
                if wp_img_url:
                    self._attach_single_field_image(
                        cat,
                        "image",
                        wp_img_url,
                        f"cat-{unique_slug}-{wp_id}",
                        is_category=True,
                    )
            self._wp_cat_map[wp_id] = cat
            self.stats.categories_inserted += 1
            return

        # Existing category update check
        preserve_seed_structure = bool(wp_meta["seed_preserved"])
        new_parent = existing.parent if (preserve_seed_structure and existing.parent_id is not None) else parent_obj
        new_desc = existing.description if (preserve_seed_structure and existing.description) else description
        new_name = existing.name if preserve_seed_structure else name
        new_sort_order = existing.sort_order if preserve_seed_structure else int(raw_cat.get("menu_order") or 0)

        needs_image_sync = bool(
            wp_img_url
            and (
                existing.wp_image_url != wp_img_url[:500]
                or existing.wp_image_id != wp_img_id
                or not existing.image
                or not existing.image.storage.exists(existing.image.name)
            )
            and not (preserve_seed_structure and existing.image and existing.image.name)
        )

        has_changes = any(
            [
                existing.wp_id != wp_id,
                existing.wp_parent_id != (wp_parent_id or None),
                existing.parent_id != (new_parent.pk if new_parent else None),
                existing.name != new_name,
                existing.description != new_desc,
                existing.sort_order != new_sort_order,
                existing.wp_metadata != wp_meta,
                needs_image_sync,
            ]
        )

        if not has_changes:
            self._wp_cat_map[wp_id] = existing
            self.stats.categories_skipped += 1
            return

        if self.dry_run:
            self._wp_cat_map[wp_id] = existing
            self.stats.categories_updated += 1
            return

        with transaction.atomic():
            existing.wp_id = wp_id
            existing.wp_parent_id = wp_parent_id or None
            existing.parent = new_parent
            existing.name = new_name
            existing.description = new_desc
            existing.sort_order = new_sort_order
            existing.wp_metadata = wp_meta
            if needs_image_sync:
                existing.wp_image_id = wp_img_id
                existing.wp_image_url = wp_img_url[:500]
            existing.save()
            if needs_image_sync:
                self._attach_single_field_image(
                    existing,
                    "image",
                    wp_img_url,
                    f"cat-{existing.slug}-{wp_id}",
                    is_category=True,
                )

        self._wp_cat_map[wp_id] = existing
        self.stats.categories_updated += 1

    def _attach_single_field_image(
        self,
        instance,
        field_name: str,
        url: str,
        stem: str,
        *,
        is_category: bool = False,
        is_brand: bool = False,
    ):
        if self.skip_images or not url:
            return
        try:
            raw_bytes = self.client.download_image(url)
            filename = safe_filename_from_url(url, stem)
            field_file = getattr(instance, field_name)
            if field_file and field_file.name and field_file.storage.exists(field_file.name):
                field_file.delete(save=False)
            field_file.save(f"{stem}-{filename}", ContentFile(raw_bytes), save=True)
            if is_category:
                self.stats.category_images_downloaded += 1
            elif is_brand:
                self.stats.brand_images_downloaded += 1
        except Exception as exc:
            self.stats.images_failed += 1
            self.logger.warning("Failed downloading image %s for %s: %s", url, instance, exc)

    def _resolve_product_brand(self, raw_prod: dict[str, Any]) -> Brand:
        """Resolve or create Brand from WP brands, tags, product name prefix, or Generic fallback."""
        wp_brands = raw_prod.get("brands") or []
        if wp_brands and isinstance(wp_brands[0], dict):
            b_data = wp_brands[0]
            b_wp_id = int(b_data["id"]) if b_data.get("id") else None
            b_name = clean_text(b_data.get("name"), max_len=120)
            b_slug = slugify(b_data.get("slug") or b_name)[:130]
            brand = (
                (self._brands_by_wp_id.get(b_wp_id) if b_wp_id else None)
                or self._brands_by_slug.get(b_slug)
                or self._brands_by_lower_name.get(b_name.lower())
            )
            if brand is not None:
                return brand
            if b_name:
                if self.dry_run:
                    return Brand(name=b_name, slug=b_slug or "generic")
                unique_slug = allocate_unique_slug(Brand, b_slug or b_name, b_wp_id or raw_prod["id"], 130)
                brand = Brand.objects.create(name=b_name, slug=unique_slug, wp_id=b_wp_id, is_active=True)
                self._brands_by_slug[brand.slug] = brand
                self._brands_by_lower_name[brand.name.lower()] = brand
                if b_wp_id:
                    self._brands_by_wp_id[b_wp_id] = brand
                self.stats.brands_inserted += 1
                return brand

        # Infer from tags matching known brand names (e.g. Poly headset tagged "HP")
        for tag in raw_prod.get("tags") or []:
            tag_name = clean_text(tag.get("name")).lower()
            if tag_name in self._brands_by_lower_name:
                return self._brands_by_lower_name[tag_name]

        # Infer from product title first token (e.g. "HP EliteBook ...")
        prod_name = clean_text(raw_prod.get("name"))
        if prod_name:
            first_word = prod_name.split()[0].lower()
            if first_word in self._brands_by_lower_name:
                return self._brands_by_lower_name[first_word]

        generic = self._brands_by_slug.get("generic") or self._brands_by_lower_name.get("generic")
        if generic is not None:
            return generic
        if self.dry_run:
            return Brand(name="Generic", slug="generic")
        generic, created = Brand.objects.get_or_create(
            slug="generic",
            defaults={"name": "Generic", "is_active": True},
        )
        if created:
            self.stats.brands_inserted += 1
        self._brands_by_slug["generic"] = generic
        self._brands_by_lower_name["generic"] = generic
        return generic

    def _resolve_category_hierarchy(
        self, raw_prod: dict[str, Any]
    ) -> tuple[Category, Category | None, Category | None]:
        """Map WooCommerce product categories onto (category, subcategory, leaf_category)."""
        assigned: list[Category] = []
        for c in raw_prod.get("categories") or []:
            wp_cid = int(c["id"]) if c.get("id") else 0
            mapped = self._wp_cat_map.get(wp_cid)
            if mapped is None and c.get("slug"):
                mapped = Category.objects.filter(slug=c["slug"]).first()
            if mapped is not None:
                assigned.append(mapped)

        if not assigned:
            fallback = Category.objects.filter(slug="uncategorized").first() or Category.objects.filter(
                parent__isnull=True
            ).first()
            if fallback is None:
                if self.dry_run:
                    fallback = Category(name="Uncategorized", slug="uncategorized")
                else:
                    fallback, _ = Category.objects.get_or_create(
                        slug="uncategorized",
                        defaults={"name": "Uncategorized", "is_active": True},
                    )
            return fallback, None, None

        def ancestor_chain(cat: Category) -> list[Category]:
            chain: list[Category] = []
            seen: set[Any] = set()
            curr: Category | None = cat
            while curr is not None:
                key = curr.pk if curr.pk is not None else id(curr)
                if key in seen:
                    break
                seen.add(key)
                chain.append(curr)
                curr = curr.parent
            chain.reverse()
            return chain

        best_chain = max((ancestor_chain(cat) for cat in assigned), key=len)
        root_cat = best_chain[0]
        sub_cat = best_chain[1] if len(best_chain) >= 2 else None
        leaf_cat = best_chain[-1] if len(best_chain) >= 3 else None
        return root_cat, sub_cat, leaf_cat

    def _sync_products(
        self,
        wp_products: list[dict[str, Any]],
        variations_by_product: dict[int, list[dict[str, Any]]],
    ):
        # Pre-index existing WP-linked products and compute candidate image URLs needing download.
        existing_by_wp_id = {
            p.wp_id: p
            for p in Product.objects.filter(wp_id__isnull=False)
            .select_related("category", "subcategory", "leaf_category", "brand", "inventory")
            .prefetch_related("images")
        }

        # Prefetch image bytes concurrently for new or changed products whose images aren't cached on disk yet.
        if not self.dry_run and not self.skip_images:
            self._prefetch_missing_product_images(wp_products, variations_by_product, existing_by_wp_id)

        total = len(wp_products)
        for idx, raw_prod in enumerate(wp_products, start=1):
            wp_id = int(raw_prod["id"])
            try:
                self._upsert_product(
                    raw_prod=raw_prod,
                    variations=variations_by_product.get(wp_id, []),
                    existing_by_wp_id=existing_by_wp_id,
                    index=idx,
                    total=total,
                )
            except Exception as exc:
                self.stats.products_failed += 1
                msg = f"Product [{idx}/{total}] wp_id={wp_id} ({raw_prod.get('slug')}): {exc}"
                self.logger.exception(msg)
                self.stats.errors.append(msg)

    def _prefetch_missing_product_images(
        self,
        wp_products: list[dict[str, Any]],
        variations_by_product: dict[int, list[dict[str, Any]]],
        existing_by_wp_id: dict[int, Product],
    ):
        urls_needed: list[str] = []
        seen_urls: set[str] = set()
        for raw_prod in wp_products:
            wp_id = int(raw_prod["id"])
            existing = existing_by_wp_id.get(wp_id)
            if existing is not None:
                payload_hash = self._compute_product_hash(raw_prod, variations_by_product.get(wp_id, []))
                if existing.wp_source_hash == payload_hash and self._product_images_intact(existing):
                    continue
                existing_urls = {
                    img.wp_source_url: img
                    for img in existing.images.all()
                    if img.wp_source_url
                }
            else:
                existing_urls = {}

            for img_meta in raw_prod.get("images") or []:
                url = str(img_meta.get("src") or "").strip()
                if not url or url in seen_urls:
                    continue
                existing_img = existing_urls.get(url)
                if existing_img and existing_img.image and existing_img.image.storage.exists(existing_img.image.name):
                    continue
                seen_urls.add(url)
                urls_needed.append(url)

        if not urls_needed:
            return

        self.logger.info("Pre-downloading %d new/updated product images...", len(urls_needed))

        def _fetch_safe(u: str):
            try:
                self.client.download_image(u)
            except Exception as exc:
                self.logger.warning("Pre-download warning for %s: %s", u, exc)

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(_fetch_safe, urls_needed))

    def _product_images_intact(self, product: Product) -> bool:
        imgs = list(product.images.all())
        if not imgs:
            return True
        return all(bool(img.image and img.image.name and img.image.storage.exists(img.image.name)) for img in imgs)

    def _compute_product_hash(
        self,
        raw_prod: dict[str, Any],
        variations: list[dict[str, Any]],
    ) -> str:
        canonical = {
            "id": raw_prod.get("id"),
            "name": raw_prod.get("name"),
            "slug": raw_prod.get("slug"),
            "type": raw_prod.get("type"),
            "status": raw_prod.get("status"),
            "catalog_visibility": raw_prod.get("catalog_visibility"),
            "featured": bool(raw_prod.get("featured")),
            "description": raw_prod.get("description"),
            "short_description": raw_prod.get("short_description"),
            "sku": raw_prod.get("sku"),
            "price": raw_prod.get("price"),
            "regular_price": raw_prod.get("regular_price"),
            "sale_price": raw_prod.get("sale_price"),
            "manage_stock": bool(raw_prod.get("manage_stock")),
            "stock_quantity": raw_prod.get("stock_quantity"),
            "stock_status": raw_prod.get("stock_status"),
            "low_stock_amount": raw_prod.get("low_stock_amount"),
            "average_rating": raw_prod.get("average_rating"),
            "rating_count": raw_prod.get("rating_count"),
            "total_sales": raw_prod.get("total_sales"),
            "weight": raw_prod.get("weight"),
            "dimensions": raw_prod.get("dimensions"),
            "categories": [c.get("id") for c in (raw_prod.get("categories") or [])],
            "brands": [b.get("id") for b in (raw_prod.get("brands") or [])],
            "tags": [t.get("name") for t in (raw_prod.get("tags") or [])],
            "attributes": raw_prod.get("attributes") or [],
            "images": [
                {"id": i.get("id"), "src": i.get("src"), "alt": i.get("alt")}
                for i in (raw_prod.get("images") or [])
            ],
            "variations": [
                {
                    "id": v.get("id"),
                    "sku": v.get("sku"),
                    "price": v.get("price"),
                    "regular_price": v.get("regular_price"),
                    "sale_price": v.get("sale_price"),
                    "stock_status": v.get("stock_status"),
                    "stock_quantity": v.get("stock_quantity"),
                    "manage_stock": v.get("manage_stock"),
                    "attributes": v.get("attributes"),
                }
                for v in variations
            ],
        }
        return canonical_hash(canonical)

    def _transform_product_fields(
        self,
        raw_prod: dict[str, Any],
        variations: list[dict[str, Any]],
        existing: Product | None,
    ) -> dict[str, Any]:
        wp_id = int(raw_prod["id"])
        name = clean_text(raw_prod.get("name"), max_len=255)
        raw_slug = str(raw_prod.get("slug") or slugify(name) or f"wp-product-{wp_id}").strip()
        exclude_pk = existing.pk if existing else None

        if existing and existing.slug == raw_slug[:260]:
            slug = existing.slug
        else:
            slug = allocate_unique_slug(Product, raw_slug, wp_id, 260, exclude_pk=exclude_pk)

        raw_sku = clean_text(raw_prod.get("sku"), max_len=64)
        if existing and existing.sku and (not raw_sku or existing.sku == raw_sku or existing.sku.startswith(f"WP-{wp_id}")):
            sku = raw_sku if (raw_sku and not Product.objects.filter(sku=raw_sku).exclude(pk=exclude_pk).exists()) else existing.sku
        else:
            sku = allocate_unique_sku(raw_sku, wp_id, exclude_pk=exclude_pk)

        regular_price = parse_decimal(raw_prod.get("regular_price"), default=None)
        sale_price = parse_decimal(raw_prod.get("sale_price"), default=None)
        effective_price = parse_decimal(raw_prod.get("price"), default=None)

        if sale_price is not None and regular_price is not None and regular_price > sale_price:
            price = sale_price
            previous_price = regular_price
        elif effective_price is not None:
            price = effective_price
            previous_price = (
                regular_price if (regular_price is not None and regular_price > effective_price) else None
            )
        elif regular_price is not None:
            price = regular_price
            previous_price = None
        else:
            price = Decimal("0.00")
            previous_price = None
            self.logger.warning("Product wp_id=%d (%s) has no price in WordPress; defaulting to 0.00.", wp_id, slug)

        short_text, short_bullets = extract_html_content(raw_prod.get("short_description") or "")
        full_text, full_bullets = extract_html_content(raw_prod.get("description") or "")

        if not short_text and full_text:
            short_text = full_text[:320].rstrip()
        highlights = (short_bullets or full_bullets)[:12]

        # Build structured specs from WooCommerce attributes & physical fields
        specs: dict[str, str] = {}
        for attr in raw_prod.get("attributes") or []:
            attr_name = clean_text(attr.get("name"))
            opts = [clean_text(o) for o in (attr.get("options") or []) if clean_text(o)]
            if attr_name and opts:
                specs[attr_name] = ", ".join(opts)
        if raw_sku:
            specs.setdefault("SKU", raw_sku)
        if str(raw_prod.get("weight") or "").strip():
            specs.setdefault("Weight", clean_text(raw_prod.get("weight")))
        dims = raw_prod.get("dimensions") or {}
        if isinstance(dims, dict) and any(str(dims.get(k) or "").strip() for k in ("length", "width", "height")):
            dim_parts = [f"{dims.get('length') or '0'} x {dims.get('width') or '0'} x {dims.get('height') or '0'}"]
            specs.setdefault("Dimensions", dim_parts[0])

        brand = self._resolve_product_brand(raw_prod)
        category, subcategory, leaf_category = self._resolve_category_hierarchy(raw_prod)

        wp_status = str(raw_prod.get("status") or "publish")
        visibility = str(raw_prod.get("catalog_visibility") or "visible")
        is_active = wp_status == "publish" and visibility != "hidden"

        rating = parse_decimal(raw_prod.get("average_rating"), default=Decimal("0.00"))
        if rating > Decimal("5.00"):
            rating = Decimal("5.00")

        tags_clean = [clean_text(t.get("name")) for t in (raw_prod.get("tags") or []) if clean_text(t.get("name"))]
        total_sales = int(raw_prod.get("total_sales") or 0)
        is_featured = bool(raw_prod.get("featured"))

        meta_clean = {
            "permalink": str(raw_prod.get("permalink") or ""),
            "catalog_visibility": visibility,
            "on_sale": bool(raw_prod.get("on_sale")),
            "total_sales": total_sales,
            "stock_status": str(raw_prod.get("stock_status") or "instock"),
            "manage_stock": bool(raw_prod.get("manage_stock")),
            "stock_quantity": raw_prod.get("stock_quantity"),
            "backorders": str(raw_prod.get("backorders") or "no"),
            "categories": [
                {"id": c.get("id"), "name": clean_text(c.get("name")), "slug": c.get("slug")}
                for c in (raw_prod.get("categories") or [])
            ],
            "date_created_gmt": raw_prod.get("date_created_gmt"),
            "date_modified_gmt": raw_prod.get("date_modified_gmt"),
            "meta_data": [
                {"key": m.get("key"), "value": m.get("value")}
                for m in (raw_prod.get("meta_data") or [])
                if m.get("key") and not str(m.get("key")).startswith("_")
            ][:30],
        }

        return {
            "wp_id": wp_id,
            "category": category,
            "subcategory": subcategory,
            "leaf_category": leaf_category,
            "brand": brand,
            "name": name,
            "slug": slug,
            "sku": sku,
            "model_number": raw_sku[:120],
            "price": price,
            "previous_price": previous_price,
            "short_description": short_text,
            "full_description": full_text,
            "specs": specs,
            "highlights": highlights,
            "is_popular": is_featured or total_sales > 0,
            "is_bestseller": is_featured,
            "rating": rating,
            "review_count": int(raw_prod.get("rating_count") or 0),
            "is_active": is_active,
            "wp_status": wp_status[:32],
            "wp_type": str(raw_prod.get("type") or "simple")[:32],
            "wp_tags": tags_clean,
            "wp_attributes": raw_prod.get("attributes") or [],
            "wp_metadata": meta_clean,
            "wp_source_hash": self._compute_product_hash(raw_prod, variations),
        }

    def _find_existing_product(self, raw_prod: dict[str, Any], existing_by_wp_id: dict[int, Product]) -> Product | None:
        wp_id = int(raw_prod["id"])
        if wp_id in existing_by_wp_id:
            return existing_by_wp_id[wp_id]

        raw_sku = clean_text(raw_prod.get("sku"), max_len=64)
        raw_slug = str(raw_prod.get("slug") or "").strip()

        if raw_sku:
            by_sku = Product.objects.filter(sku=raw_sku, wp_id__isnull=True).first()
            if by_sku is not None:
                return by_sku

        if raw_slug:
            by_slug = Product.objects.filter(slug=raw_slug, wp_id__isnull=True).first()
            if by_slug is not None and (not raw_sku or by_slug.sku == raw_sku or by_slug.sku.startswith("WP-")):
                return by_slug

        return None

    def _upsert_product(
        self,
        *,
        raw_prod: dict[str, Any],
        variations: list[dict[str, Any]],
        existing_by_wp_id: dict[int, Product],
        index: int,
        total: int,
    ):
        wp_id = int(raw_prod["id"])
        existing = self._find_existing_product(raw_prod, existing_by_wp_id)
        source_hash = self._compute_product_hash(raw_prod, variations)

        if existing is not None:
            inv_ok = hasattr(existing, "inventory") and existing.inventory is not None
            if (
                existing.wp_id == wp_id
                and existing.wp_source_hash == source_hash
                and inv_ok
                and self._product_images_intact(existing)
            ):
                self.stats.products_skipped += 1
                return

        if self.dry_run:
            self._transform_product_fields(raw_prod, variations, existing)
            if existing is None:
                self.stats.products_inserted += 1
            else:
                self.stats.products_updated += 1
            return

        fields = self._transform_product_fields(raw_prod, variations, existing)

        with transaction.atomic():
            if existing is None:
                product = Product.objects.create(**fields)
                created = True
            else:
                product = existing
                for attr, val in fields.items():
                    setattr(product, attr, val)
                product.save()
                created = False

            self._sync_product_inventory(product, raw_prod)
            self._sync_product_variations(product, variations)
            self._sync_product_images(product, raw_prod)

        existing_by_wp_id[wp_id] = product
        if created:
            self.stats.products_inserted += 1
            self.logger.info(
                "Imported new product [%d/%d]: wp_id=%d sku=%s id=%s",
                index,
                total,
                wp_id,
                product.sku,
                product.id,
            )
        else:
            self.stats.products_updated += 1
            self.logger.info(
                "Updated existing product [%d/%d]: wp_id=%d sku=%s id=%s",
                index,
                total,
                wp_id,
                product.sku,
                product.id,
            )

    def _sync_product_inventory(self, product: Product, raw_prod: dict[str, Any]):
        manage_stock = bool(raw_prod.get("manage_stock"))
        stock_qty = raw_prod.get("stock_quantity")
        stock_status = str(raw_prod.get("stock_status") or "instock").lower()
        low_threshold = raw_prod.get("low_stock_amount")
        threshold = max(1, int(low_threshold)) if low_threshold is not None else 5

        if manage_stock and stock_qty is not None:
            desired_qty = max(0, int(stock_qty))
        elif stock_status == "outofstock":
            desired_qty = 0
        elif stock_status == "onbackorder":
            desired_qty = 3
        else:
            desired_qty = 20

        inv, created = Inventory.objects.get_or_create(
            product=product,
            defaults={
                "quantity_on_hand": desired_qty,
                "reserved_quantity": 0,
                "low_stock_threshold": threshold,
            },
        )
        if not created:
            # Never lower below active reservations.
            safe_qty = max(desired_qty, inv.reserved_quantity)
            if inv.quantity_on_hand != safe_qty or inv.low_stock_threshold != threshold:
                inv.quantity_on_hand = safe_qty
                inv.low_stock_threshold = threshold
                inv.save()

    def _sync_product_variations(self, product: Product, variations: list[dict[str, Any]]):
        if not variations:
            return
        for var in variations:
            v_id = int(var["id"])
            v_sku = clean_text(var.get("sku"), max_len=64) or f"{product.sku[:45]}-V{v_id}"
            attrs_dict = {
                clean_text(a.get("name")): clean_text(a.get("option"))
                for a in (var.get("attributes") or [])
                if clean_text(a.get("name"))
            }
            v_name = " / ".join(attrs_dict.values())[:150] or f"Option #{v_id}"
            v_price = parse_decimal(var.get("price") or var.get("regular_price"), default=None)

            variant, _ = ProductVariant.objects.update_or_create(
                sku=v_sku,
                defaults={
                    "product": product,
                    "variant_name": v_name,
                    "attributes": attrs_dict,
                    "price_override": v_price,
                    "is_active": str(var.get("status") or "publish") == "publish",
                },
            )
            v_manage = bool(var.get("manage_stock"))
            v_qty = var.get("stock_quantity")
            v_status = str(var.get("stock_status") or "instock").lower()
            qty = max(0, int(v_qty)) if (v_manage and v_qty is not None) else (0 if v_status == "outofstock" else 10)
            inv, inv_created = Inventory.objects.get_or_create(
                variant=variant,
                defaults={"quantity_on_hand": qty, "reserved_quantity": 0},
            )
            if not inv_created:
                safe_qty = max(qty, inv.reserved_quantity)
                if inv.quantity_on_hand != safe_qty:
                    inv.quantity_on_hand = safe_qty
                    inv.save()

    def _sync_product_images(self, product: Product, raw_prod: dict[str, Any]):
        if self.skip_images:
            return

        wp_images = raw_prod.get("images") or []
        existing_imgs = list(product.images.all())
        by_wp_img_id = {img.wp_image_id: img for img in existing_imgs if img.wp_image_id is not None}
        by_url = {img.wp_source_url: img for img in existing_imgs if img.wp_source_url}

        seen_wp_img_ids: set[int] = set()
        kept_pks: set[Any] = set()

        for idx, img_meta in enumerate(wp_images):
            wp_img_id = int(img_meta["id"]) if img_meta.get("id") else None
            src_url = str(img_meta.get("src") or "").strip()
            alt_text = clean_text(img_meta.get("alt") or raw_prod.get("name"), max_len=255)
            is_primary = idx == 0

            if not src_url:
                continue
            if wp_img_id is not None:
                if wp_img_id in seen_wp_img_ids:
                    continue
                seen_wp_img_ids.add(wp_img_id)

            existing_img = (by_wp_img_id.get(wp_img_id) if wp_img_id is not None else None) or by_url.get(src_url)
            if (
                existing_img is not None
                and existing_img.wp_source_url == src_url[:500]
                and existing_img.image
                and existing_img.image.name
                and existing_img.image.storage.exists(existing_img.image.name)
            ):
                kept_pks.add(existing_img.pk)
                self.stats.images_reused += 1
                update_fields = []
                if existing_img.alt_text != alt_text:
                    existing_img.alt_text = alt_text
                    update_fields.append("alt_text")
                if existing_img.is_primary != is_primary:
                    existing_img.is_primary = is_primary
                    update_fields.append("is_primary")
                if existing_img.sort_order != idx:
                    existing_img.sort_order = idx
                    update_fields.append("sort_order")
                if existing_img.wp_image_id != wp_img_id:
                    existing_img.wp_image_id = wp_img_id
                    update_fields.append("wp_image_id")
                if update_fields:
                    existing_img.save(update_fields=[*update_fields, "updated_at"])
                continue

            try:
                raw_bytes = self.client.download_image(src_url)
            except Exception as exc:
                self.stats.images_failed += 1
                self.logger.warning(
                    "Image download failed for wp_id=%s (%s): %s", raw_prod["id"], src_url, exc
                )
                continue

            img_hash = hashlib.sha256(raw_bytes).hexdigest()
            filename = safe_filename_from_url(src_url, f"wp-{raw_prod['id']}-{idx}")

            img_obj = existing_img or ProductImage(product=product)
            img_obj.alt_text = alt_text
            img_obj.is_primary = is_primary
            img_obj.sort_order = idx
            img_obj.wp_image_id = wp_img_id
            img_obj.wp_source_url = src_url[:500]
            img_obj.wp_source_hash = img_hash

            if img_obj.image and img_obj.image.name and img_obj.image.storage.exists(img_obj.image.name):
                img_obj.image.delete(save=False)
            target_filename = f"{product.slug[:90]}-{idx}-{filename}"
            img_obj.image.save(target_filename, ContentFile(raw_bytes), save=True)
            kept_pks.add(img_obj.pk)
            self.stats.product_images_downloaded += 1

        # Remove stale WP-managed gallery images no longer present on WP product
        # (only when at least 1 WP image remains or WP gallery intentionally empty, while keeping manual non-WP uploads).
        for old_img in existing_imgs:
            if old_img.wp_image_id is not None and old_img.pk not in kept_pks:
                if old_img.image and old_img.image.name and old_img.image.storage.exists(old_img.image.name):
                    old_img.image.delete(save=False)
                old_img.delete()


def configure_logging(log_file: Path, verbose: bool = False) -> logging.Logger:
    """Configure console and rotating file logging for migration observability."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("wordpress_product_migration")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False
    logger.handlers.clear()

    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s")

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    stream_handler.setFormatter(fmt)

    file_handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)

    logger.addHandler(stream_handler)
    logger.addHandler(file_handler)
    return logger


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Idempotently migrate products & categories from WordPress/WooCommerce into Paceven.",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("WP_BASE_URL", DEFAULT_WP_BASE_URL),
        help="Base WordPress site URL.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Connect, extract, and compute migration plan without modifying DB or media files.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Skip downloading category, brand, and product images.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max number of products to process (useful for smoke tests).",
    )
    parser.add_argument(
        "--export-json",
        default=os.environ.get("WP_EXPORT_JSON", str(DEFAULT_EXPORT_PATH)),
        help="Path to write raw extracted WordPress catalog snapshot JSON.",
    )
    parser.add_argument(
        "--log-file",
        default=os.environ.get("WP_MIGRATION_LOG_FILE", str(DEFAULT_LOG_PATH)),
        help="Path for persistent migration log file.",
    )
    parser.add_argument(
        "--lock-file",
        default=os.environ.get("WP_MIGRATION_LOCK_FILE", str(DEFAULT_LOCK_PATH)),
        help="Path for concurrency lockfile.",
    )
    parser.add_argument(
        "--wait-lock",
        action="store_true",
        help="Wait for an active migration lock instead of failing immediately.",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit non-zero if any category or product fails to migrate.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logger = configure_logging(Path(args.log_file), verbose=args.verbose)

    try:
        with MigrationLock(Path(args.lock_file), wait=args.wait_lock):
            client = WordPressWooClient(
                base_url=args.base_url,
                wc_key=os.environ.get("WC_CONSUMER_KEY", ""),
                wc_secret=os.environ.get("WC_CONSUMER_SECRET", ""),
                username=os.environ.get("WP_USERNAME", ""),
                app_password=os.environ.get("WP_APP_PASSWORD", ""),
                password=os.environ.get("WP_PASSWORD", ""),
                logger=logger,
            )
            export_path = Path(args.export_json) if args.export_json else None
            migrator = WordPressCatalogMigrator(
                client=client,
                logger=logger,
                dry_run=args.dry_run,
                skip_images=args.skip_images,
                limit=args.limit,
                export_path=export_path,
            )
            stats = migrator.run()
    except Exception as exc:
        logger.exception("WordPress migration failed fatally: %s", exc)
        return 1

    summary = stats.to_summary_text(dry_run=args.dry_run)
    logger.info("\n%s", summary)

    if stats.errors:
        logger.warning("Encountered %d record error(s):", len(stats.errors))
        for err in stats.errors[:25]:
            logger.warning("  - %s", err)

    if args.fail_on_error and stats.total_failed > 0:
        logger.error("Exiting non-zero due to --fail-on-error (%d failed records).", stats.total_failed)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
