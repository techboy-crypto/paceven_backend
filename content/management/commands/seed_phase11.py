from datetime import datetime
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from content.models import BlogCategory, BlogPost, StoreContactInfo

DEFAULT_FRONTEND_IMAGES_DIR = Path(
    r"e:\Auroratech\dukatech-main\dukatech-main\public\images"
)

BLOG_CATEGORIES_SEED = [
    {"name": "Buying Guides", "slug": "buying-guides", "sort_order": 1},
    {"name": "Products", "slug": "products", "sort_order": 2},
    {"name": "How Tos", "slug": "how-tos", "sort_order": 3},
]

BLOG_POSTS_SEED = [
    {
        "slug": "routers-buying-guide",
        "title": "Routers: What They Are, Main Types & How to Choose the Right One",
        "short_title": "Routers",
        "category": "Buying Guides",
        "published_date": "2026-06-21",
        "read_time": "9 min read",
        "author_name": "Paceven Hardware Lab",
        "image_filename": "blog-routers.jpg",
        "excerpt": (
            "Having reliable access to the internet is crucial for any modern work or home "
            "environment. Learn how dual-band, Wi-Fi 6, mesh, and 5G routers differ so you "
            "can choose the ideal fit."
        ),
        "is_featured": True,
        "tags": ["Wi-Fi 6", "Networking", "Home Office", "Routers"],
        "content_blocks": [
            {
                "heading": "Why Your Router Choice Matters More Than Your ISP Speed Alone",
                "paragraphs": [
                    "Even the fastest fiber connection feels sluggish when bottlenecked by an underpowered router. Modern offices and smart homes juggle dozens of concurrent devices—from laptops and IP phones to 4K TVs and cloud security cameras.",
                    "Upgrading to a modern Wi-Fi 6 (802.11ax) or Tri-Band mesh router introduces OFDMA and MU-MIMO scheduling, allowing simultaneous data streams without latency spikes during video calls.",
                ],
            },
            {
                "heading": "Main Types of Routers Compared",
                "paragraphs": [
                    "Single-unit dual-band routers work well for apartments and compact offices up to 1,200 sq ft. Multi-node Mesh Wi-Fi systems eliminate dead zones across multi-story homes and expansive workspaces using unified SSID handoff.",
                    "For teams without fiber coverage or requiring automatic failover, 4G/5G LTE business routers combine SIM cellular connectivity with Gigabit WAN ports for uninterrupted uptime.",
                ],
            },
            {
                "heading": "Key Specifications to Check Before Buying",
                "paragraphs": [
                    "Look for Gigabit Ethernet LAN/WAN ports (never settle for 10/100 Mbps ports on fiber lines), WPA3 encryption support, and external high-gain antennas or dedicated beamforming arrays.",
                    "If you plan to expand later with ceiling-mounted access points, select ecosystems with unified controller apps such as TP-Link Omada or Ubiquiti UniFi.",
                ],
            },
        ],
    },
    {
        "slug": "how-to-find-the-right-ups-device",
        "title": "How to find the right UPS device",
        "short_title": "How to find the right UPS device",
        "category": "How Tos",
        "published_date": "2025-11-27",
        "read_time": "8 min read",
        "author_name": "Power Systems Team",
        "image_filename": "blog-ups.jpg",
        "excerpt": (
            "Protect workstations, POS terminals, and network racks from sudden blackouts and "
            "voltage surges by sizing your VA capacity and battery topology accurately."
        ),
        "is_featured": False,
        "tags": ["UPS", "Power Backup", "Workstations", "Servers"],
        "content_blocks": [
            {
                "heading": "Calculate Your Total Wattage Load First",
                "paragraphs": [
                    "Add up the wattage of every critical device you need kept online—desktop PC, monitor, router, and NAS—and multiply by 1.25 for headroom. Remember that VA ratings translate to roughly 60%–70% real Watts depending on power factor.",
                ],
            },
            {
                "heading": "Line-Interactive vs. Online Double-Conversion",
                "paragraphs": [
                    "Line-interactive UPS units (650VA–2000VA) are cost-effective for office PCs and routers, offering AVR voltage regulation. Online double-conversion rackmount UPS units deliver zero-millisecond transfer time and pure sine wave output for servers and sensitive studio equipment.",
                ],
            },
        ],
    },
    {
        "slug": "benefits-of-wireless-access-points",
        "title": "The benefits of wireless Access Points",
        "short_title": "The benefits of wireless Access Points",
        "category": "Products",
        "published_date": "2025-09-14",
        "read_time": "6 min read",
        "author_name": "Enterprise Networking Desk",
        "image_filename": "prod-router.jpg",
        "excerpt": (
            "Discover why dedicated PoE wireless access points outperform consumer range "
            "extenders for dense office floors, hospitality venues, and large residences."
        ),
        "is_featured": False,
        "tags": ["Access Points", "PoE", "Wi-Fi 6", "Enterprise"],
        "content_blocks": [
            {
                "heading": "True Seamless Roaming & Higher Client Density",
                "paragraphs": [
                    "Unlike repeaters that halve bandwidth with every hop, wired PoE access points connect directly to a central switch over Cat6 cabling—delivering full throughput and fast 802.11k/v/r roaming as staff walk between rooms.",
                ],
            },
            {
                "heading": "Single-Cable Power & Clean Ceiling Mounting",
                "paragraphs": [
                    "Power over Ethernet (PoE+) eliminates cluttered wall adapters near ceiling tiles and enables centralized rebooting or VLAN segmentation for guest vs. staff traffic.",
                ],
            },
        ],
    },
    {
        "slug": "essentials-of-an-office-network",
        "title": "The essentials of an office network",
        "short_title": "The essentials of an office network",
        "category": "Buying Guides",
        "published_date": "2025-07-15",
        "read_time": "7 min read",
        "author_name": "Paceven Hardware Lab",
        "image_filename": "blog-office-net.jpg",
        "excerpt": (
            "From managed PoE switches and Cat6 patch panels to firewall gateways and battery "
            "backup, here is the foundational hardware checklist for a reliable SME office."
        ),
        "is_featured": False,
        "tags": ["Office Setup", "Switches", "Structured Cabling"],
        "content_blocks": [
            {
                "heading": "Core Building Blocks for Reliability",
                "paragraphs": [
                    "A dependable office network balances five layers: a dual-WAN gateway router, a managed PoE switch, ceiling access points, a wall-mount 6U/9U cabinet with neat patch cabling, and a line-interactive UPS.",
                ],
            },
            {
                "heading": "Planning for Future Growth",
                "paragraphs": [
                    "Always reserve 30% spare ports on your PoE switch so adding IP desk phones, biometric attendance units, or CCTV cameras never forces an unexpected switch replacement.",
                ],
            },
        ],
    },
    {
        "slug": "choosing-business-laptop-2026",
        "title": "Intel Core Ultra vs. Core i7: Choosing the Right Business Laptop",
        "short_title": "Intel Core Ultra vs. Core i7 Laptops",
        "category": "Buying Guides",
        "published_date": "2026-05-10",
        "read_time": "5 min read",
        "author_name": "Paceven Computing Team",
        "image_filename": "prod-laptop-dell.jpg",
        "excerpt": (
            "Compare battery efficiency, integrated NPU AI acceleration, RAM upgradability, "
            "and display panels across modern ASUS, Dell, HP, and Lenovo business laptops."
        ),
        "is_featured": False,
        "tags": ["Laptops", "Intel Core Ultra", "Dell", "ASUS"],
        "content_blocks": [
            {
                "heading": "Performance & All-Day Battery Life",
                "paragraphs": [
                    "Intel Core Ultra processors pair efficiency cores with a dedicated NPU for background video-call effects and local AI workloads while extending unplugged productivity well past a full workday.",
                ],
            },
        ],
    },
]


def _attach_image_if_available(instance, field_name, images_dir, filename):
    if not filename or not images_dir.exists():
        return
    src = images_dir / filename
    if not src.exists():
        return
    field = getattr(instance, field_name)
    if not field:
        field.save(filename, ContentFile(src.read_bytes()), save=True)


class Command(BaseCommand):
    help = "Seed Phase 11 blog categories and editorial posts idempotently."

    def add_arguments(self, parser):
        parser.add_argument(
            "--images-dir",
            type=str,
            default=str(DEFAULT_FRONTEND_IMAGES_DIR),
            help="Directory containing frontend blog image assets.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        images_dir = Path(options["images_dir"])
        categories_by_name = {}

        for cat in BLOG_CATEGORIES_SEED:
            obj, _ = BlogCategory.objects.update_or_create(
                slug=cat["slug"],
                defaults={
                    "name": cat["name"],
                    "sort_order": cat["sort_order"],
                    "is_active": True,
                },
            )
            categories_by_name[obj.name] = obj

        for post_spec in BLOG_POSTS_SEED:
            category = categories_by_name[post_spec["category"]]
            dt = datetime.strptime(post_spec["published_date"], "%Y-%m-%d")
            published_at = timezone.make_aware(dt)

            post, _ = BlogPost.objects.update_or_create(
                slug=post_spec["slug"],
                defaults={
                    "category": category,
                    "author_name": post_spec["author_name"],
                    "title": post_spec["title"],
                    "short_title": post_spec["short_title"],
                    "excerpt": post_spec["excerpt"],
                    "content_blocks": post_spec["content_blocks"],
                    "read_time": post_spec["read_time"],
                    "tags": post_spec["tags"],
                    "is_featured": post_spec["is_featured"],
                    "is_published": True,
                    "published_at": published_at,
                },
            )
            _attach_image_if_available(
                post, "featured_image", images_dir, post_spec.get("image_filename")
            )

        if not StoreContactInfo.objects.exists():
            StoreContactInfo.objects.create(
                address="Tech Hub Plaza M2, Kimathi Way, Nairobi",
                phone_number="0739315099",
                email_address="sales@paceven.co.ke",
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(BLOG_CATEGORIES_SEED)} blog categories and {len(BLOG_POSTS_SEED)} blog posts."
            )
        )