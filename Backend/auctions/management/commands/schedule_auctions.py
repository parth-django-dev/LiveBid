from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from auctions.finalization import schedule_close
from auctions.models import AuctionItem


class Command(BaseCommand):
    help = "Schedule existing active auctions, including overdue auctions."

    def handle(self, *args, **options):
        if not settings.LIVEBID_PGLATER:
            raise CommandError("Enable LIVEBID_PGLATER first.")
        created = 0
        for item in AuctionItem.objects.filter(is_active=True).only("end_time").iterator():
            created += schedule_close(item) is not None
        self.stdout.write(f"Scheduled {created} auction closures.")
