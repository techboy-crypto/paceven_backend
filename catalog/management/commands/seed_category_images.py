from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.management.commands.seed_phase3 import (
    SHORTCUT_CONFIG,
    _attach_image,
    resolve_images_dir,
)
from catalog.models import Category


class Command(BaseCommand):
    """Idempotently attach shortcut category images from bundled backend assets."""

    help = "Attach category shortcut images to existing Category records without duplicating data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--images-dir",
            default="",
            help="Optional directory containing category image files (defaults to catalog/assets/images).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Overwrite existing category images even if already set.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report which category images would be attached without modifying the DB or media files.",
        )
        parser.add_argument(
            "--fail-on-missing",
            action="store_true",
            help="Exit with CommandError if the images directory, any image file, or a shortcut category is missing.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        images_dir = resolve_images_dir(options.get("images_dir") or "")
        force = bool(options["force"])
        dry_run = bool(options["dry_run"])
        fail_on_missing = bool(options["fail_on_missing"])

        if images_dir is None:
            msg = "Category images directory not found; skipping category image seeding."
            self.stderr.write(self.style.WARNING(msg))
            if fail_on_missing:
                raise CommandError(msg)
            return

        if not dry_run and not Category.objects.exists():
            call_command("seed_phase3", "--images-dir", "__nonexistent__")

        ordered_shortcuts = sorted(
            SHORTCUT_CONFIG.items(),
            key=lambda item: item[1]["order"],
        )

        attached = 0
        skipped = 0
        missing_categories = 0
        missing_files = 0

        for slug, config in ordered_shortcuts:
            filename = config["image"]
            category = Category.objects.filter(slug=slug).first()
            if category is None:
                missing_categories += 1
                self.stderr.write(
                    self.style.WARNING(f"Shortcut category '{slug}' does not exist in DB; skipping.")
                )
                continue

            source_path = Path(images_dir) / filename
            if not source_path.is_file():
                missing_files += 1
                self.stderr.write(
                    self.style.WARNING(f"Category image file not found: {source_path}")
                )
                continue

            if not force and _has_valid_image(category, filename):
                skipped += 1
                continue

            if not dry_run:
                _attach_image(category, "image", filename, images_dir, overwrite=force)

            attached += 1
            action = "Would attach" if dry_run else "Attached"
            self.stdout.write(f"{action} '{filename}' -> category '{slug}'.")

        mode = "DRY-RUN" if dry_run else "LIVE"
        summary = (
            f"Category image seed summary ({mode}): "
            f"total={len(ordered_shortcuts)}, attached={attached}, skipped={skipped}, "
            f"missing_categories={missing_categories}, missing_files={missing_files}"
        )
        self.stdout.write(
            self.style.SUCCESS(summary)
            if missing_categories == 0 and missing_files == 0
            else self.style.WARNING(summary)
        )

        if fail_on_missing and (missing_categories > 0 or missing_files > 0):
            raise CommandError(summary)


def _has_valid_image(category: Category, expected_filename: str) -> bool:
    """Return True if category already references a present image (preserving custom uploads)."""
    if not category.image or not category.image.name:
        return False
    # Re-seed if DB holds the seed filename (e.g. after ephemeral disk reset) and file is gone.
    if Path(category.image.name).name == expected_filename:
        return category.image.storage.exists(category.image.name)
    return True
