# LiveBid

LiveBid is a real-time auction platform built with React, Django Channels, Redis, and PostgreSQL. Sellers list items with a starting price and deadline. Bidders see price changes in the same auction room without refreshing the page.

[Local setup](#local-setup) · [API](#api) · [Performance](#performance) · [Testing](TESTING.md) · [Deployment](#deployment)

## Try it with two accounts

1. As a seller, create a listing with a short deadline and an opening price.
2. Open the listing in a private browser window and sign in as a different user.
3. Place a bid and watch the price and bid history update in both windows.
4. Bid near the deadline to see the anti-sniping extension. After closing, check the result under **Ended** and **My Bids**.

## How bidding works

```mermaid
flowchart LR
    UI[React] -->|HTTP| API[Django views]
    UI <-->|WebSocket| WS[Django Channels]
    API -->|Listings and history| DB[(PostgreSQL)]
    API -->|Read cache| R[(Redis)]
    WS <-->|Bid checks and room events| R
    WS -->|Persist bids| DB
    Worker[Deadline worker] -->|Finalize auctions| DB
```

- **Bid ordering.** A Redis Lua script checks the current leader and minimum increment before updating the leading bid. The check and update run atomically in Redis. PostgreSQL persistence is a separate step.
- **Live updates.** Django Channels broadcasts accepted bids to viewers in the auction room. Concurrent joins in the same event loop share an in-flight auction lookup.
- **Catalog reads.** Django filters and sorts the full catalog before returning a featured auction and up to 24 grid items. The first three default pages are cached. Catalog and detail reads can fall back to PostgreSQL if Redis fails. Live bidding still requires Redis.
- **Closing auctions.** Celery schedules deadlines by default. The optional [pgLater scheduler](https://github.com/parth-django-dev/pgLater) can enqueue deadlines in the same PostgreSQL transaction as the auction. See [pgLater setup](PGLATER.md) before enabling it.

## Local setup

Use Python 3.13, Node.js 22.12+ with npm, a PostgreSQL database that accepts TLS connections, and Redis. The examples use PowerShell from the repository root.

### 1. Install dependencies

```powershell
git clone https://github.com/parth-django-dev/LiveBid.git
cd LiveBid
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix frontend ci --include=optional
```

### 2. Configure the backend

Copy [.env.example](.env.example) to `.env` at the repository root if you don't already have one. Generate a local secret with:

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Replace the placeholders below with your own values. Django requires TLS for PostgreSQL in the current settings.

```dotenv
DEBUG=True
SECRET_KEY=replace-with-generated-key
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require
REDIS_URL=redis://127.0.0.1:6379/0
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:5173
CSRF_TRUSTED_ORIGINS=http://localhost:5173
```

Existing process variables take precedence over the file. If you use the same Redis instance for Celery, omit `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` so both inherit `REDIS_URL`. For a TLS-enabled provider, use its `rediss://` connection string.

### 3. Point Vite at the local server

Create `frontend/.env.local` with:

```dotenv
VITE_BACKEND_URL=http://127.0.0.1:8000
```

Leave `VITE_API_URL` and `VITE_WS_URL` unset locally. This lets Vite proxy `/api`, `/media`, and `/ws` to your local backend. The proxy otherwise defaults to a hosted service.

### 4. Start the application

Make sure PostgreSQL and Redis are reachable. Run each block in its own terminal from the repository root.

**Django and WebSockets**

```powershell
.\.venv\Scripts\Activate.ps1
python Backend/manage.py migrate
cd Backend
python -m daphne -b 127.0.0.1 -p 8000 Backend.asgi:application
```

**Celery worker** — the solo pool is for local development.

```powershell
.\.venv\Scripts\Activate.ps1
cd Backend
python -m celery -A Backend worker -l info --pool=solo
```

**React**

```powershell
npm --prefix frontend run dev
```

Open [localhost:5173](http://localhost:5173). To check the backend independently, open the [first catalog page](http://127.0.0.1:8000/api/active-auctions/?page=1). An empty database should return JSON with an empty `AuctionList`.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/active-auctions/?page=1` | Browse the catalog |
| GET | `/api/auction/<id>/` | Auction details and the 20 most recent bids |
| POST | `/api/create-auction/` | Create a listing with an optional image |
| GET | `/api/my-bids/`, `/api/my-listings/` | Signed-in user's dashboard |
| GET | `/api/user/`, `/api/csrf-token/` | Session and CSRF information |
| POST | `/api/register/`, `/api/login/`, `/api/logout/` | Account and session actions |
| WebSocket | `/ws/auction/<id>/` | Submit bids and receive room updates |

For example, find live camera listings ordered by closing time:

```http
GET /api/active-auctions/?page=1&status=live&sort=ending_soon&q=camera
```

Use `live` or `ended` for status. Sort by `highest_bid`, `lowest_bid`, `ending_soon`, or `newest`. The highest-priced match appears separately in `featured`. The grid excludes it on every page. Omitting `page` selects the legacy full-list response.

## Performance

One local [k6 run](Backend/auctions/reads.js) used 10 virtual users for 15 seconds against 50 auctions and 1,250 bids. Each iteration fetched a catalog page and an auction detail, then waited 200 ms.

| HTTP read metric | Observed result |
| --- | ---: |
| Requests | 1,368 |
| Throughput | 90.02 requests/s |
| Median latency | 3.48 ms |
| 95th percentile latency | 34.99 ms |
| Failed requests | 0 |

The test used SQLite, an in-memory cache, and a loopback server. These figures describe local HTTP reads only. The separate 50-client WebSocket test uses mocked Redis and metadata access to verify connection handling and lookup sharing. Neither test measures production bidding capacity.

### Run the checks

With the Python environment active, run:

```powershell
python Backend/manage.py test auctions --exclude-tag=load
npm --prefix frontend run lint
npm --prefix frontend run build
```

Install k6 on your PATH to run `python Backend/manage.py test auctions --tag=load`. See [TESTING.md](TESTING.md) for the thresholds and test environment.

## Deployment

- **Backend** — from `Backend/`, run migrations with `python manage.py migrate` and serve HTTP and WebSockets with `daphne -b 0.0.0.0 -p $PORT Backend.asgi:application`.
- **Worker** — run `celery -A Backend worker -l info` as a separate background process. Give it the same database and broker configuration as the web service.
- **Frontend** — build `frontend/` with `npm run build` and publish `dist/`. Set `VITE_API_URL` to the HTTPS web service origin and `VITE_WS_URL` to its WSS origin before building. Check [Vercel rewrites](frontend/vercel.json) if you proxy API or media requests.
- **Configuration** — set `DEBUG=False`, restrict allowed hosts and trusted origins, and keep credentials out of Git and all `VITE_*` variables. Configure `CLOUDINARY_URL` for persistent uploads on ephemeral hosts.

If the catalog fails after deployment, request `/api/active-auctions/?page=1` directly on the web service and check its runtime logs. A successful build alone doesn't verify database access or the URL embedded in the frontend.
