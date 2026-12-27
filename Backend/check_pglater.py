"""Run the LiveBid integration check from the AuctionPlatform checkout."""

import asyncio, subprocess, time, uuid
import os, sys, pathlib

os.chdir(pathlib.Path(__file__).resolve().parent)
if not __debug__:
    raise RuntimeError("Assertions must be enabled")
worker = sys.argv[1:] == ["--worker"]
if not sys.argv[1:]:
    container = subprocess.check_output(
        ["docker", "run", "--rm", "-d", "-p", "127.0.0.1::6379", "redis:7"], text=True
    ).strip()
    try:
        address = subprocess.check_output(["docker", "port", container, "6379/tcp"], text=True)
        os.environ["LIVEBID_TEST_PORT"] = str(int(address.split(":")[-1]))
        subprocess.run(
            [sys.executable, str(pathlib.Path(__file__).resolve()), "--check"], check=True
        )
    finally:
        subprocess.run(["docker", "stop", container], check=True, stdout=subprocess.DEVNULL)
    sys.exit(0)

port = int(os.environ["LIVEBID_TEST_PORT"])
if not worker:
    os.environ["LIVEBID_SCHEMA"] = "live_" + uuid.uuid4().hex
    os.environ["POSTGRES_PASSWORD"] = (
        pathlib.Path("../../pgLater/.env").read_text().strip().split("=", 1)[1]
    )
os.environ.update(
    ENV_FILE="__no_test_env__",
    SECRET_KEY="local-tests-only",
    REDIS_URL=f"redis://127.0.0.1:{port}/0",
    CELERY_BROKER_URL="memory://",
    CELERY_RESULT_BACKEND="cache+memory://",
    DATABASE_URL="sqlite:///:memory:",
    LIVEBID_PGLATER="true",
    DJANGO_SETTINGS_MODULE="Backend.settings",
)
root = pathlib.Path("../../pgLater").resolve()
sys.path.insert(0, str(root / "src"))
sys.path.append(str(root / ".venv/Lib/site-packages"))
import django, psycopg
from django.conf import settings

schema = os.environ["LIVEBID_SCHEMA"]
settings.DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "pglater_test",
        "HOST": "127.0.0.1",
        "PORT": "55432",
        "USER": "postgres",
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "OPTIONS": {"options": "-csearch_path=" + schema, "hostaddr": "127.0.0.1"},
    }
}
settings.CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
django.setup()
from django.core.management import call_command

if worker:
    call_command("runjobs", queue="auctions", no_listen=True, lease_seconds=3)
    sys.exit(0)


def start_worker():
    return subprocess.Popen([sys.executable, str(pathlib.Path(__file__).resolve()), "--worker"])


from django.db import transaction, connections
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta
from auctions.models import AuctionItem
from auctions.finalization import close_if_due
from psycopg import sql

from channels.testing import WebsocketCommunicator


async def socket_check(item, user, port):
    from auctions import consumers
    import redis.asyncio as redis

    conn = redis.Redis(host="127.0.0.1", port=port, decode_responses=True)
    consumers.redis_client = conn
    sock = WebsocketCommunicator(consumers.AuctionConsumer.as_asgi(), "/")
    sock.scope.update(user=user, url_route={"kwargs": {"item_id": str(item.pk)}})
    try:
        assert (await sock.connect())[0]
        await sock.send_json_to({"type": "bid", "amount": "150"})
        msg = await sock.receive_json_from(timeout=5)

        assert msg["type"] == "bid_update" and msg["extended"]
        keys = ("demo:bid", "demo:bidder")
        await conn.mset({keys[0]: "200", keys[1]: "other"})
        assert not await conn.eval(
            consumers.AuctionConsumer.RESTORE_LEADER, 2, *keys, "150", "buyer", "100", ""
        )
        assert await conn.eval(
            consumers.AuctionConsumer.RESTORE_LEADER, 2, *keys, "200", "other", "150", "buyer"
        )
        assert await conn.mget(*keys) == ["150", "buyer"]
        print("Redis compensation checks passed")
    finally:
        await sock.disconnect()
        await conn.aclose()


def run(port):
    proc = None
    with psycopg.connect(
        "host=127.0.0.1 port=55432 dbname=pglater_test user=postgres",
        password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True,
    ) as db:
        ident = sql.Identifier(schema)
        db.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            db.execute(sql.SQL("SET search_path TO {}").format(ident))
            for m in sorted((root / "migrations").glob("*.sql")):
                db.execute(m.read_text())
            call_command("migrate", interactive=False, verbosity=0)
            buyer = User.objects.create(username="buyer")

            def lot(seconds):
                now = timezone.now()
                return AuctionItem.objects.create(
                    title="Demo",
                    description="Demo",
                    start_price=100,
                    start_time=now,
                    end_time=now + timedelta(seconds=seconds),
                )

            with transaction.atomic():
                lot(1)
                transaction.set_rollback(True)
            assert not AuctionItem.objects.exists() and db.execute(
                "select count(*) from jobs"
            ).fetchone() == (0,)
            item = lot(5)
            asyncio.run(socket_check(item, buyer, port))
            deadline = AuctionItem.objects.get(pk=item.pk).end_time
            item.refresh_from_db()
            assert deadline == item.end_time and item.end_time > timezone.now() + timedelta(
                seconds=55
            )
            assert db.execute("select count(*) from jobs").fetchone() == (2,)
            call_command("schedule_auctions")
            assert db.execute("select count(*) from jobs").fetchone() == (2,)
            empty = lot(1)
            proc = start_worker()

            def wait_jobs(n, status="done", attempts=1):
                until = time.monotonic() + 15
                while time.monotonic() < until and proc.poll() is None:
                    if db.execute(
                        "select count(*) from jobs where status=%s and attempts=%s",
                        (status, attempts),
                    ).fetchone() == (n,):
                        return
                    time.sleep(0.2)
                raise RuntimeError(db.execute("select status,last_error from jobs").fetchall())

            wait_jobs(2)
            item.refresh_from_db()
            empty.refresh_from_db()
            assert item.is_active and not empty.is_active and empty.winner_id is None
            print("rollback, extension, backfill, stale delivery, no-bid close passed", flush=True)
            proc.terminate()
            proc.wait(timeout=10)
            item.end_time = timezone.now() + timedelta(seconds=1)
            item.save(update_fields=["end_time"])
            # Hold the auction lock so the worker cannot finish before the kill.
            with transaction.atomic():
                AuctionItem.objects.select_for_update().get(pk=item.pk)
                proc = start_worker()
                wait_jobs(1, "running")
                proc.kill()
                proc.wait(timeout=10)
            item.refresh_from_db()
            assert item.is_active
            proc = start_worker()
            wait_jobs(1, "done", 2)
            print("Recovered an expired worker lease on attempt two")
            item.refresh_from_db()
            assert not item.is_active and item.winner_id == buyer.pk and item.current_bid == 150
            close_if_due(item.pk)
            assert db.execute("select count(*) from jobs").fetchone() == (4,)
            print("live worker winner and repeated close passed")
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            connections.close_all()
            if db.info.transaction_status:
                db.execute("ROLLBACK")
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


run(port)
