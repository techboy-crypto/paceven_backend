import os
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from catalog.models import Brand, Category
from promotions.models import Banner

DEFAULT_ASSETS_IMAGES_DIR = Path(settings.BASE_DIR) / "catalog" / "assets" / "images"
DEFAULT_FRONTEND_IMAGES_DIR = Path(
    r"e:\Auroratech\dukatech-main\dukatech-main\public\images"
)


def resolve_images_dir(explicit_dir=""):
    """Resolve an image asset directory, honoring explicit overrides cleanly."""
    if explicit_dir:
        explicit_path = Path(explicit_dir)
        return explicit_path if explicit_path.is_dir() else None

    candidates = []
    env_dir = os.environ.get("PRODUCT_IMAGES_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.extend(
        [
            DEFAULT_ASSETS_IMAGES_DIR,
            Path(settings.BASE_DIR) / "media" / "seed_images",
            DEFAULT_FRONTEND_IMAGES_DIR,
        ]
    )
    for path in candidates:
        if path and path.is_dir():
            return path
    return None

CATEGORY_TREE = [
    {
        "name": "Cameras & Photography",
        "slug": "cameras-photography",
        "description": "Mirrorless cameras, DSLRs, lenses, drones, lighting, and professional surveillance systems.",
        "subcategories": [
            {"name": "Bags & Cases", "slug": "camera-bags-cases", "items": []},
            {"name": "Camcorders", "slug": "camcorders", "items": []},
            {"name": "Camera Accessories", "slug": "camera-accessories", "items": []},
            {"name": "Digital SLRs", "slug": "digital-slrs", "items": []},
            {"name": "Drones", "slug": "drones", "items": []},
            {"name": "Flashes", "slug": "flashes", "items": []},
            {"name": "Lenses", "slug": "lenses", "items": []},
            {"name": "Lighting & Studio", "slug": "lighting-studio", "items": []},
            {"name": "Microphones", "slug": "microphones", "items": []},
            {"name": "Mirrorless Cameras", "slug": "mirrorless-cameras", "items": []},
            {"name": "Point & Shoot Cameras", "slug": "point-shoot-cameras", "items": []},
            {"name": "Sports & Action Cameras", "slug": "action-cameras", "items": []},
            {
                "name": "Surveillance (CCTV)",
                "slug": "surveillance-cctv",
                "items": [
                    {"name": "Security Accessories", "slug": "security-accessories"},
                    {"name": "Dahua & TP-Link CCTV", "slug": "cctv-cameras"},
                ],
            },
        ],
    },
    {
        "name": "Computing",
        "slug": "computing",
        "description": "Business laptops, workstations, desktops, crisp IPS monitors, storage drives, and UPS systems.",
        "subcategories": [
            {
                "name": "Computer Accessories",
                "slug": "computer-accessories",
                "items": [
                    {"name": "Bags & Cases", "slug": "laptop-bags"},
                    {"name": "Chargers & Adapters", "slug": "chargers-adapters"},
                    {"name": "Headsets & Headphones", "slug": "headsets"},
                    {"name": "Logitech Peripherals", "slug": "logitech"},
                ],
            },
            {"name": "Computer Components", "slug": "computer-components", "items": []},
            {
                "name": "Desktops",
                "slug": "desktops",
                "items": [
                    {"name": "Dell Desktops", "slug": "dell-desktops"},
                    {"name": "HP Desktops", "slug": "hp-desktops"},
                    {"name": "Lenovo Desktops", "slug": "lenovo-desktops"},
                ],
            },
            {
                "name": "Drives & Storage",
                "slug": "drives-storage",
                "items": [
                    {"name": "NVMe SSDs", "slug": "nvme-ssds"},
                    {"name": "External Hard Drives", "slug": "external-drives"},
                ],
            },
            {"name": "GPS & Navigation", "slug": "gps-navigation", "items": []},
            {
                "name": "Laptops",
                "slug": "laptops",
                "items": [
                    {"name": "Asus Laptops", "slug": "asus-laptops"},
                    {"name": "Dell Laptops", "slug": "dell-laptops"},
                    {"name": "HP Laptops", "slug": "hp-laptops"},
                    {"name": "Lenovo Laptops", "slug": "lenovo-laptops"},
                    {"name": "Microsoft Surface", "slug": "microsoft-surface"},
                ],
            },
            {
                "name": "Monitors",
                "slug": "monitors",
                "items": [
                    {"name": "Dell Monitors", "slug": "dell-monitors"},
                    {"name": "HP Monitors", "slug": "hp-monitors"},
                    {"name": "Lenovo Monitors", "slug": "lenovo-monitors"},
                ],
            },
            {"name": "Power Accessories", "slug": "power-accessories", "items": []},
            {"name": "Projectors & Screens", "slug": "projectors", "items": []},
            {"name": "Signage & Interactive", "slug": "signage", "items": []},
            {
                "name": "UPS",
                "slug": "ups",
                "items": [{"name": "UPS Accessories", "slug": "ups-accessories"}],
            },
            {"name": "Video Conferencing", "slug": "video-conferencing", "items": []},
        ],
    },
    {
        "name": "Gaming",
        "slug": "gaming",
        "description": "Next-generation gaming consoles, controllers, headsets, and bestselling titles.",
        "subcategories": [
            {"name": "Gaming Consoles", "slug": "gaming-consoles", "items": []},
            {"name": "PlayStation Accessories", "slug": "playstation-accessories", "items": []},
            {"name": "PlayStation Games", "slug": "playstation-games", "items": []},
            {"name": "Xbox Accessories", "slug": "xbox-accessories", "items": []},
            {"name": "Xbox Games", "slug": "xbox-games", "items": []},
        ],
    },
    {
        "name": "Household Appliances",
        "slug": "household-appliances",
        "description": "Smart refrigerators, freestanding cookers, air fryers, microwaves, and laundry machines.",
        "subcategories": [
            {"name": "Air Fryers", "slug": "air-fryers", "items": []},
            {"name": "Blenders", "slug": "blenders", "items": []},
            {"name": "Coffee Makers", "slug": "coffee-makers", "items": []},
            {"name": "Cookers", "slug": "cookers", "items": []},
            {"name": "Electric Kettles", "slug": "electric-kettles", "items": []},
            {"name": "Freezers", "slug": "freezers", "items": []},
            {"name": "Microwaves", "slug": "microwaves", "items": []},
            {"name": "Refrigerators", "slug": "refrigerators", "items": []},
            {"name": "Washing Machines & Dryers", "slug": "washing-machines", "items": []},
            {"name": "Water Dispensers", "slug": "water-dispensers", "items": []},
        ],
    },
    {
        "name": "Networking Equipment",
        "slug": "networking-equipment",
        "description": "Managed PoE switches, enterprise Wi-Fi 6 routers, access points, firewalls, and racks.",
        "subcategories": [
            {
                "name": "Access Points",
                "slug": "access-points",
                "items": [
                    {"name": "TP-Link Omada", "slug": "tp-link-ap"},
                    {"name": "Ubiquiti UniFi", "slug": "ubiquiti-ap"},
                ],
            },
            {"name": "Server Cabinets", "slug": "cabinets", "items": []},
            {"name": "Extenders & Bridges", "slug": "extenders-bridges", "items": []},
            {"name": "Firewalls & Security", "slug": "firewalls", "items": []},
            {"name": "IP Phones & PBX", "slug": "ip-phones", "items": []},
            {"name": "Routers", "slug": "routers", "items": []},
            {"name": "Servers", "slug": "servers", "items": []},
            {
                "name": "Switches",
                "slug": "switches",
                "items": [
                    {"name": "D-Link Switches", "slug": "dlink-switches"},
                    {"name": "Ubiquiti Switches", "slug": "ubiquiti-switches"},
                ],
            },
            {"name": "Networking Accessories", "slug": "networking-accessories", "items": []},
        ],
    },
    {
        "name": "Office Solutions",
        "slug": "office-solutions",
        "description": "All-in-one tank printers, scanners, shredders, toners, and VoIP business hardware.",
        "subcategories": [
            {
                "name": "Printers",
                "slug": "printers",
                "items": [
                    {"name": "Epson EcoTank", "slug": "epson-printers"},
                    {"name": "HP LaserJet", "slug": "hp-printers"},
                    {"name": "Canon PIXMA", "slug": "canon-printers"},
                ],
            },
            {"name": "Printer Ink & Toner", "slug": "ink-toner", "items": []},
            {"name": "Scanners", "slug": "scanners", "items": []},
            {"name": "Shredders", "slug": "shredders", "items": []},
            {"name": "Laminators & Binders", "slug": "laminators-binders", "items": []},
            {"name": "Money & Bill Counters", "slug": "bill-counters", "items": []},
            {"name": "Label Makers & Tapes", "slug": "labels-tapes", "items": []},
            {"name": "Telephones / VoIP", "slug": "voip-phones", "items": []},
        ],
    },
    {
        "name": "Phones & Tablets",
        "slug": "phones-tablets",
        "description": "Flagship 5G smartphones, pro tablets, smartwatches, and genuine charging accessories.",
        "subcategories": [
            {"name": "Smartphones", "slug": "smartphones", "items": []},
            {"name": "Tablets", "slug": "tablets", "items": []},
            {"name": "Smartwatches", "slug": "smartwatches", "items": []},
            {"name": "Feature Phones", "slug": "feature-phones", "items": []},
            {
                "name": "Mobile Accessories",
                "slug": "mobile-accessories",
                "items": [
                    {"name": "Cables & Hubs", "slug": "cables-hubs"},
                    {"name": "Cases & Covers", "slug": "cases-covers"},
                    {"name": "Chargers & Power Banks", "slug": "chargers-powerbanks"},
                ],
            },
        ],
    },
    {
        "name": "TV, Video & Audio",
        "slug": "tv-video-audio",
        "description": "4K QLED & OLED smart TVs, soundbars, home theaters, and wireless Bluetooth audio.",
        "subcategories": [
            {
                "name": "TVs",
                "slug": "tvs",
                "items": [
                    {"name": "Samsung TVs", "slug": "samsung-tvs"},
                    {"name": "Hisense TVs", "slug": "hisense-tvs"},
                    {"name": "TCL & Skyworth TVs", "slug": "tcl-tvs"},
                ],
            },
            {"name": "Sound Bars", "slug": "sound-bars", "items": []},
            {"name": "Home Theaters", "slug": "home-theaters", "items": []},
            {"name": "Bluetooth Speakers", "slug": "bluetooth-speakers", "items": []},
            {"name": "Audio Earbuds & Headphones", "slug": "earbuds-headphones", "items": []},
        ],
    },
]

SHORTCUT_CONFIG = {
    "laptops": {
        "label": "Laptops",
        "image": "cat-laptop.jpg",
        "gradient": "linear-gradient(135deg, #3b82f6 0%, #7c3aed 100%)",
        "order": 1,
    },
    "cameras-photography": {
        "label": "Cameras",
        "image": "cat-camera.jpg",
        "gradient": "linear-gradient(135deg, #10b981 0%, #0d9488 100%)",
        "order": 2,
    },
    "gaming-consoles": {
        "label": "Gaming Consoles",
        "image": "hero-console.jpg",
        "gradient": "linear-gradient(135deg, #475569 0%, #1e293b 100%)",
        "order": 3,
    },
    "refrigerators": {
        "label": "Refrigerators",
        "image": "cat-fridge.jpg",
        "gradient": "linear-gradient(135deg, #64748b 0%, #334155 100%)",
        "order": 4,
    },
    "cookers": {
        "label": "Cookers",
        "image": "cat-cooker.jpg",
        "gradient": "linear-gradient(135deg, #2563eb 0%, #6d28d9 100%)",
        "order": 5,
    },
    "switches": {
        "label": "Network Switches",
        "image": "cat-switch.jpg",
        "gradient": "linear-gradient(135deg, #38bdf8 0%, #2563eb 100%)",
        "order": 6,
    },
    "printers": {
        "label": "Printers",
        "image": "cat-printer.jpg",
        "gradient": "linear-gradient(135deg, #9ca3af 0%, #4b5563 100%)",
        "order": 7,
    },
    "tvs": {
        "label": "TVs",
        "image": "cat-tv.jpg",
        "gradient": "linear-gradient(135deg, #eab308 0%, #ca8a04 100%)",
        "order": 8,
    },
}

BRANDS = [
    "ASUS",
    "Apple",
    "Beko",
    "D-Link",
    "DJI",
    "Dahua",
    "Dell",
    "EVI",
    "Epson",
    "HP",
    "Lenovo",
    "Microsoft",
    "Philips",
    "Samsung",
    "Sony",
    "TP-Link",
    "Ubiquiti",
    "Vention",
]

BANNERS = [
    # 3 Hero Slides
    {
        "placement": Banner.Placement.HERO,
        "slot_key": "slide-monitor",
        "eyebrow": "",
        "title": "HP 527sf Series 5",
        "subtitle": "",
        "specs": [
            "27 Inch FHD Monitor",
            "IPS Panel",
            "100Hz Refresh Rate",
            "Ports: 2 HDMI, 1 VGA",
        ],
        "previous_price": Decimal("27500.00"),
        "price": Decimal("25000.00"),
        "discount_text": "Save KSh 2,500 (-9%)",
        "cta_label": "Shop Now",
        "cta_url": "/product/hp-527sf-series-5-27-fhd-monitor",
        "image_file": "hero-monitor.jpg",
        "image_alt": "HP 527sf Series 5 27 Inch FHD IPS Monitor",
        "layout": "contained-right",
        "theme": "",
        "sort_order": 1,
    },
    {
        "placement": Banner.Placement.HERO,
        "slot_key": "slide-console",
        "eyebrow": "Next-Gen Gaming",
        "title": "LOOKS BETTER,\nSOUNDS BETTER,\nPLAYS BETTER",
        "subtitle": (
            "Power your next generation of play with an immersive console built "
            "for speed, 4K detail, and discovery."
        ),
        "specs": [],
        "previous_price": Decimal("92000.00"),
        "price": Decimal("84500.00"),
        "discount_text": "Save KSh 7,500 (-8%)",
        "cta_label": "Let's Play",
        "cta_url": "/product/playstation-5-slim-disc-edition-1tb",
        "image_file": "hero-console.jpg",
        "image_alt": "Next-generation gaming console and wireless controller",
        "layout": "split-bleed",
        "theme": "",
        "sort_order": 2,
    },
    {
        "placement": Banner.Placement.HERO,
        "slot_key": "slide-laptop",
        "eyebrow": "ASUS Vivobook Series",
        "title": "WORK SMARTER,\nCREATE FASTER",
        "subtitle": "",
        "specs": [
            "13th Gen Intel Core i7-1355U",
            "12GB DDR4 • 512GB NVMe SSD",
            '14" Full HD Anti-Glare Display',
            "Windows 11 Home Pre-Installed",
        ],
        "previous_price": Decimal("85000.00"),
        "price": Decimal("77000.00"),
        "discount_text": "Save KSh 8,000 (-9%)",
        "cta_label": "Shop Laptops",
        "cta_url": "/product/asus-vivobook-14-x1404-i7-1355u",
        "image_file": "prod-laptop-blue.jpg",
        "image_alt": "ASUS Vivobook 14 Ultrabook Laptop",
        "layout": "contained-right",
        "theme": "",
        "sort_order": 3,
    },
    # 5 Promo Bento Cards
    {
        "placement": Banner.Placement.BENTO,
        "slot_key": "col1Top",
        "eyebrow": "Apple",
        "title": "AirPods",
        "subtitle": "With Personalized Spatial Audio",
        "specs": [],
        "previous_price": None,
        "price": None,
        "discount_text": "",
        "cta_label": "Show more",
        "cta_url": "/category/earbuds-headphones",
        "image_file": "promo-earbuds.jpg",
        "image_alt": "Apple AirPods",
        "layout": "",
        "theme": "dark-black",
        "sort_order": 1,
    },
    {
        "placement": Banner.Placement.BENTO,
        "slot_key": "col1Bottom",
        "eyebrow": "Microsoft",
        "title": "Xbox Series S",
        "subtitle": "Best Value in Gaming",
        "specs": [],
        "previous_price": None,
        "price": None,
        "discount_text": "",
        "cta_label": "Show more",
        "cta_url": "/category/gaming-consoles",
        "image_file": "prod-console.jpg",
        "image_alt": "Microsoft Xbox Series S",
        "layout": "",
        "theme": "ice-light",
        "sort_order": 2,
    },
    {
        "placement": Banner.Placement.BENTO,
        "slot_key": "col2Center",
        "eyebrow": "DJI Mavic 3 Pro",
        "title": "Inspiration in Focus",
        "subtitle": "",
        "specs": [],
        "previous_price": None,
        "price": None,
        "discount_text": "",
        "cta_label": "Show more",
        "cta_url": "/category/drones",
        "image_file": "promo-drone.jpg",
        "image_alt": "DJI Mavic 3 Pro Drone",
        "layout": "",
        "theme": "full-image",
        "sort_order": 3,
    },
    {
        "placement": Banner.Placement.BENTO,
        "slot_key": "col3Top",
        "eyebrow": "Apple",
        "title": "Watch Ultra 2",
        "subtitle": "Elegance woven into every band",
        "specs": [],
        "previous_price": None,
        "price": None,
        "discount_text": "",
        "cta_label": "Show more",
        "cta_url": "/category/smartwatches",
        "image_file": "promo-watch.jpg",
        "image_alt": "Apple Watch Ultra 2",
        "layout": "",
        "theme": "warm-cream",
        "sort_order": 4,
    },
    {
        "placement": Banner.Placement.BENTO,
        "slot_key": "col3Bottom",
        "eyebrow": "XBOX Games",
        "title": "Follow Your Dream",
        "subtitle": "Available for every kind of player",
        "specs": [],
        "previous_price": None,
        "price": None,
        "discount_text": "",
        "cta_label": "Show more",
        "cta_url": "/category/gaming",
        "image_file": "",
        "image_alt": "XBOX Games",
        "layout": "",
        "theme": "navy-dark",
        "sort_order": 5,
    },
]


def _attach_image(instance, field_name, filename, images_dir, *, overwrite=False):
    """Attach an image from the assets folder when present and missing (or when overwrite=True)."""
    if not filename or not images_dir:
        return False
    source_path = Path(images_dir) / filename
    if not source_path.is_file():
        return False
    field = getattr(instance, field_name)
    if field and field.name:
        if not overwrite and (Path(field.name).name != filename or field.storage.exists(field.name)):
            return False
        if overwrite and field.storage.exists(field.name):
            field.delete(save=False)
    target_name = field.field.generate_filename(instance, filename)
    if field.storage.exists(target_name):
        field.storage.delete(target_name)
    field.save(filename, ContentFile(source_path.read_bytes()), save=True)
    return True


class Command(BaseCommand):
    help = "Seed Phase 3 categories, shortcut cards, 18 brands, and 8 homepage banners."

    def add_arguments(self, parser):
        parser.add_argument(
            "--images-dir",
            default="",
            help="Optional path to directory containing image assets (defaults to catalog/assets/images).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        images_dir = resolve_images_dir(options["images_dir"])

        cat_count = 0
        for main_idx, main_data in enumerate(CATEGORY_TREE, start=1):
            main_obj = self._upsert_category(
                slug=main_data["slug"],
                name=main_data["name"],
                description=main_data["description"],
                parent=None,
                sort_order=main_idx,
                images_dir=images_dir,
            )
            cat_count += 1

            for sub_idx, sub_data in enumerate(main_data["subcategories"], start=1):
                sub_desc = (
                    f"Explore top-rated {sub_data['name'].lower()} backed by local "
                    "manufacturer warranty and nationwide courier delivery."
                )
                sub_obj = self._upsert_category(
                    slug=sub_data["slug"],
                    name=sub_data["name"],
                    description=sub_desc,
                    parent=main_obj,
                    sort_order=sub_idx,
                    images_dir=images_dir,
                )
                cat_count += 1

                for leaf_idx, leaf_data in enumerate(sub_data.get("items", []), start=1):
                    leaf_desc = (
                        f"Shop curated {leaf_data['name']} with verified performance "
                        "specs and genuine warranty coverage."
                    )
                    self._upsert_category(
                        slug=leaf_data["slug"],
                        name=leaf_data["name"],
                        description=leaf_desc,
                        parent=sub_obj,
                        sort_order=leaf_idx,
                        images_dir=images_dir,
                    )
                    cat_count += 1

        for brand_name in BRANDS:
            Brand.objects.update_or_create(
                slug=slugify(brand_name),
                defaults={"name": brand_name, "is_active": True},
            )

        for banner_data in BANNERS:
            data = dict(banner_data)
            image_file = data.pop("image_file", "")
            banner, _ = Banner.objects.update_or_create(
                placement=data["placement"],
                slot_key=data["slot_key"],
                defaults={**data, "is_active": True},
            )
            _attach_image(banner, "image", image_file, images_dir)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {cat_count} categories, {len(BRANDS)} brands, and {len(BANNERS)} banners."
            )
        )

    def _upsert_category(self, *, slug, name, description, parent, sort_order, images_dir):
        shortcut = SHORTCUT_CONFIG.get(slug)
        defaults = {
            "name": name,
            "description": description,
            "parent": parent,
            "sort_order": sort_order,
            "is_active": True,
            "is_shortcut": bool(shortcut),
            "shortcut_label": shortcut["label"] if shortcut else "",
            "gradient_css": shortcut["gradient"] if shortcut else "",
            "shortcut_sort_order": shortcut["order"] if shortcut else 0,
        }
        category, _ = Category.objects.update_or_create(slug=slug, defaults=defaults)
        if shortcut:
            _attach_image(category, "image", shortcut["image"], images_dir)
        return category
