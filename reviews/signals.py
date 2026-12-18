from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from reviews.models import Review
from reviews.services import recalculate_product_rating


@receiver(post_save, sender=Review)
def _sync_rating_on_review_save(sender, instance, **kwargs):
    recalculate_product_rating(instance.product_id)


@receiver(post_delete, sender=Review)
def _sync_rating_on_review_delete(sender, instance, **kwargs):
    recalculate_product_rating(instance.product_id)