"""Deadline-aware auction closing shared by new jobs and old Celery deliveries."""

from datetime import timezone as dt_timezone

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.cache import cache
from django.db import transaction
from django.db.models.functions import Now

from .catalog_cache import CATALOG_KEYS
from .models import AuctionItem, Bid


def schedule_close(item, using="default"):
    from pglater.django import enqueue

    deadline = item.end_time.astimezone(dt_timezone.utc)
    return enqueue(
        "livebid.finalize",
        {"item_id": item.pk},
        run_at=deadline,
        key=f"livebid:close:{item.pk}:{deadline.isoformat()}",
        queue="auctions",
        using=using,
    )


def broadcast(event):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(f"auction_{event['item_id']}", event)


@transaction.atomic
def close_if_due(item_id):
    # Claiming a job does not lock the application row. Recheck the deadline
    # here in case a bid extended the auction while this job was in flight.
    item = AuctionItem.objects.select_for_update().filter(
        pk=item_id, is_active=True, end_time__lte=Now()
    ).first()
    if item is None:
        return

    top = Bid.objects.filter(item=item).select_related("user").order_by("-amount", "id").first()
    item.winner_id = top.user_id if top else None
    if top:
        item.current_bid = top.amount
    item.is_active = False
    item.save(update_fields=["current_bid", "winner", "is_active"])
    event = {
        "type": "auction_ended",
        "item_id": item.pk,
        "winner": top.user.username if top else None,
        "winning_bid": float(top.amount if top else item.start_price),
    }
    transaction.on_commit(
        lambda: cache.delete_many([f"auction_details_{item.pk}", *CATALOG_KEYS]),
        robust=True,
    )
    transaction.on_commit(lambda: broadcast(event), robust=True)
