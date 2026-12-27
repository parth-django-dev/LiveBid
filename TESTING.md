# Local verification

From the project root with the Python dependencies installed and k6 on PATH, run

    python Backend/manage.py test auctions

Use --exclude-tag=load for just the Django checks or --tag=load for k6 alone.
The runner uses a temporary SQLite database, local cache, in-memory channels and
a loopback Django test server. It skips Daphne. No hosted URL is needed.

The 15-second HTTP workload uses 10 virtual users, each reading the list and
a rotating detail page before waiting 200 ms. The fixture has 50 auctions and
1,250 bids. Every response must pass the content checks, with zero HTTP
failures and aggregate p95 below 500 ms. Record http_reqs, http_req_failed
and p(95) together with these settings. This measures local reads only.
It does not establish production capacity or concurrent WebSocket bid throughput.

For frontend checks run in frontend/

    npm ci --include=optional
    npm run lint
    npm run build
