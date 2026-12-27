from django.db.models import OuterRef, Subquery

from .models import AuctionItem, Bid


def auction_summaries():
    leader = Bid.objects.filter(item_id=OuterRef("pk")).order_by("-amount", "id")
    return AuctionItem.objects.select_related("seller", "winner").only(
        "id", "title", "description", "image", "start_time", "end_time",
        "start_price", "current_bid", "is_active", "seller__username", "winner__username",
    ).annotate(
        top_amount=Subquery(leader.values("amount")[:1]),
        top_user=Subquery(leader.values("user__username")[:1]),
    )
