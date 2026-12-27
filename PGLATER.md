# LiveBid auction deadlines with pgLater

This is an opt-in path. The default continues using Celery for new auction
deadlines. Redis still handles bidding and Channels. Other Celery tasks and
previously dispatched ETA messages can still need a Celery worker.

## Local setup

Use the LiveBid Python environment with PostgreSQL, Redis and the pgLater
source checkout beside AuctionPlatform. From the AuctionPlatform root:

```powershell
python -m pip install -e "../pgLater[django]"
```

Apply missing SQL files in order to the **same database and schema** as
AuctionItem with a migration role. Use the SQL files under ../pgLater/migrations:
001_jobs.sql, 002_schedules.sql and 003_notify.sql. They are not Django
migrations. Do not apply them twice. Test on a disposable local database first.
Ensure the application role can read and write the queue tables and sequences.

Set LIVEBID_PGLATER=true in the configuration shared by the web, Celery and
pgLater processes. Existing dotenv values take precedence here. Restart all
processes with the same release. From the repository root:

```powershell
python Backend/manage.py check
python Backend/manage.py schedule_auctions
python Backend/manage.py runjobs --queue auctions --no-listen
```

The last command is a separate long-running worker. Use a supervisor in a
deployment. The existing Procfile does not launch it. The polling flag works
with transaction pooling. Use a direct PostgreSQL connection to enable
session-based notifications. Keep the web and queue worker on the default
Django database alias.

## Semantics

- Saving an active item and scheduling its UTC deadline share one transaction.
  A key based on item ID and deadline deduplicates repeated saves and backfill.
  Bulk inserts and direct queryset updates bypass save. Run schedule_auctions
  after importing active auctions. It includes overdue rows.
- With the flag enabled the WebSocket waits for the database bid and any
  extension job to commit before acknowledging. This adds a database round
  trip to the bid path. Earlier latency measurements do not cover this mode.
- Old deadline jobs remain in the queue. They lock and recheck active state
  and the current deadline before selecting the highest persisted bid.
  A deleted, already closed or extended item requires no action.
- Redis and PostgreSQL cannot commit together. On persistence errors a
  best-effort conditional Redis update restores the database leader if the
  failed bid is still current. A crash or outage can still require repair.
  Cache invalidation and the auction_ended event are best effort after commit.
- Monitor dead jobs. Backfill does not revive dead or cancelled rows or a
  previously consumed key if the exact same deadline is reused. Review the
  job before manually retrying it.
- Before disabling this mode, arrange replacement deadlines for outstanding
  auctions. Switching the flag off alone does not move queued work to Celery.

## Local crash recovery check

From AuctionPlatform with the LiveBid virtual environment active, run

```powershell
python Backend/check_pglater.py
```

Use the sibling pgLater checkout with its local .env password and Docker
PostgreSQL running on 127.0.0.1:55432 with database pglater_test. Install
the Django extra as above and Channels testing dependencies including Daphne.
Docker needs the redis:7 image. The script starts a loopback-only Redis
container and creates a random PostgreSQL schema. It cleans up both on
normal exit or test failure. Channels and Django caching run in memory.

The check submits a WebSocket bid, verifies the extension survives the old
deadline, then blocks finalization with a row lock and kills a worker after
claim. A fresh worker must recover the expired lease and record the winning
bid on attempt two. This exercises a crash before the database close commits.
