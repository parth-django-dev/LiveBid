from datetime import timedelta
from pathlib import Path
import subprocess
from unittest.mock import patch

from redis.exceptions import RedisError

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import RequestFactory, LiveServerTestCase, TestCase, tag
from django.utils import timezone

from .models import AuctionItem, Bid
from .tasks import finalize_auction
from . import views


def seed(count):
    now = timezone.now()
    seller = User.objects.create(username="seller")
    buyer = User.objects.create(username="buyer")
    AuctionItem.objects.bulk_create([
        AuctionItem(title=f"Lot {i}", seller=seller, start_price=100,
                    start_time=now, end_time=now + timedelta(hours=1))
        for i in range(count)
    ])
    items = list(AuctionItem.objects.order_by("id"))
    Bid.objects.bulk_create([
        Bid(item=item, user=buyer, amount=150 + i * 50)
        for item in items for i in range(25)
    ])
    cache.clear()
    return items[0], buyer


class AuctionTests(TestCase):
    def setUp(self):
        self.item, self.buyer = seed(10)
        self.url = f"/api/auction/{self.item.pk}/"
        self.addCleanup(cache.clear)

    def test_dashboard_query_budget(self):
        import json
        request = RequestFactory().get("/")
        request.user = self.buyer
        with self.assertNumQueries(1):
            rows = json.loads(views.my_bids(request).content)["bids"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["my_highest_bid"], 1350)
        self.assertTrue(rows[0]["is_leading"])
        request.user = self.item.seller
        with self.assertNumQueries(1):
            listings = json.loads(views.my_listings(request).content)["listings"]
        self.assertEqual(len(listings), 10)
        self.assertEqual(listings[0]["highest_bidder"], "buyer")

    def test_uncached_reads_when_redis_unavailable(self):
        with patch.object(views, "cache") as unavailable, self.assertLogs(views.logger):
            unavailable.get.side_effect = RedisError()
            unavailable.set.side_effect = RedisError()
            rows = self.client.get("/api/active-auctions/").json()["AuctionList"]
            self.assertEqual(len(rows), 10)
            self.assertEqual(self.client.get(self.url).json()["current_bid"], 1350)

    def test_list_query_budget(self):
        with self.assertNumQueries(1):
            rows = self.client.get("/api/active-auctions/").json()["AuctionList"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["current_bid"], 1350)
        with self.assertNumQueries(0):
            self.client.get("/api/active-auctions/")

    def test_leader_outside_recent_history(self):
        first = self.item.bids.order_by("id").first()
        Bid.objects.filter(pk=first.pk).update(amount=3000)
        with self.assertNumQueries(2):
            data = self.client.get(self.url).json()
        self.assertEqual(len(data["bids_List"]), 20)
        self.assertEqual(data["current_bid"], 3000)
        self.assertEqual(data["min_next_bid"], 3100)
        with self.assertNumQueries(0):
            self.assertEqual(self.client.get(self.url).json(), data)

    def test_expiry_and_finalization(self):
        self.item.end_time = timezone.now() - timedelta(seconds=1)
        self.item.save()
        data = self.client.get(self.url).json()
        self.assertFalse(data["is_active"])
        self.assertEqual(data["winner"], "buyer")
        finalize_auction(self.item.pk)
        self.item.refresh_from_db()
        self.assertEqual(self.item.winner, self.buyer)
        self.assertEqual(self.item.current_bid, 1350)

    def test_bid_restrictions(self):
        for user in (self.item.seller, self.buyer):
            with self.assertRaises(ValidationError):
                Bid.objects.create(user=user, item=self.item, amount=1500)

    def test_private_routes(self):
        for path in ("my-bids", "my-listings"):
            self.assertEqual(self.client.get(f"/api/{path}/").status_code, 401)

    def test_missing_lot(self):
        self.assertEqual(self.client.get("/api/auction/999999/").status_code, 404)


@tag("load")
class LocalLoadTest(LiveServerTestCase):
    host = "127.0.0.1"

    def test_reads(self):
        seed(50)
        self.addCleanup(cache.clear)
        subprocess.run([
            "k6", "run", "--quiet", "--no-usage-report",
            "-e", f"BASE={self.live_server_url}",
            str(Path(__file__).with_name("reads.js")),
        ], check=True, timeout=90)
