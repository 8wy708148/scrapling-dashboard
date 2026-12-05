# Scrapling Dashboard for BW

Open **Scrapling** after **RAG** in BW Workbench to submit and monitor web scraping jobs. The React page lives in BW Workbench and the worker lives in this fork.

| Original dashboard feature | BW Workbench |
| --- | --- |
| Local/VPS toggle, custom/default address and token | Switch beside the title. The last address becomes the default. The token lasts for the page session. |
| VPS diagnostics | Authenticated API availability, Docker container status, memory, and running/queued task counts. |
| Fetcher, AsyncFetcher, DynamicFetcher and StealthyFetcher | HTTP, concurrent HTTP, standard JavaScript Chromium and Scrapling Chromium. Scrapling 0.5 removed DynamicFetcher; the standard browser mode uses Patchright directly. Browser options cover headless and network-idle waiting. |
| Job submission and spider endpoint | Single page, a list of seed URLs, sequential pagination or link-following. Set the page limit, delay and HTTP concurrency. |
| Per-job proxy and rotation | Enter one proxy or a list of endpoints. Rotation cycles among supplied proxies as requests start. |
| Adaptive scraping | Save matched elements in SQLite, then relocate them on subsequent pages from the same site. |
| Task cards and session statistics | State, fetched pages, extracted rows, error count, progress bar, elapsed time and an estimate based on the page limit. Includes working stop and delete actions. |
| Live logs | Select a job and open **运行日志**. The authenticated event stream replays history and follows new entries. |
| Inline results and exports | Table, JSON and CSV previews, direct CSV from the task list, and full JSON/CSV exports. Results include source URL, tag, attributes, and links or images when present. |
| Docker setup | BW Compose starts the worker locally. The standalone Compose file and deployment script run it on a VPS. |

The original implementation is documented in its [README](https://github.com/victorkjung/scrapling-dashboard/blob/5433062/README.md). It lists scheduling and notifications as extensions.

## Local

From the `bw-family` directory, with your local `scrapling:local` image available:

```sh
docker compose up -d --build --wait workbench scrapling-dashboard
```

Open <http://127.0.0.1:8770/scrapling>. BW Workbench forwards requests through `/api/scrapling`. The worker uses its own Docker network. The `scrapling_dashboard` volume holds job history, logs, results, and adaptive selector data.

## VPS

On your VPS, clone this fork's `bw-workbench` branch, and set a long random token before deployment:

```sh
git clone -b bw-workbench https://github.com/8wy708148/scrapling-dashboard.git
cd scrapling-dashboard
umask 077
printf 'SCRAPLING_DASHBOARD_TOKEN=%s\n' "$(openssl rand -hex 32)" > .env
./deploy-vps.sh your.scrapling.example
```

Point the domain at the VPS and make TCP 80 and 443 reachable for Caddy. On the BW page select **VPS**, then enter the HTTPS address and the token from the VPS `.env`. A loopback deployment is also available with `./deploy-vps.sh` without an argument. If you access that instance through an SSH local port forward, use the forwarded loopback URL in the workbench.

The VPS worker pulls Scrapling 0.5.2 through the Xuanyuan registry and installs Python dependencies through Tsinghua. An optional `SCRAPLING_DASHBOARD_PROXY` supplies the worker's default proxy. Jobs continue on the VPS when the workbench closes.

## API

The worker supports `GET /diagnostics`, `GET|POST /jobs`, `GET|DELETE /jobs/{id}`, `POST /jobs/{id}/cancel`, `GET /jobs/{id}/results?format=json|csv` and `GET /jobs/{id}/logs?after=<id>` (server-sent events). Remote requests require the configured Bearer token. `GET /health` is the Compose readiness check.

Based on [victorkjung/scrapling-dashboard](https://github.com/victorkjung/scrapling-dashboard), licensed under MIT. The [Scrapling library](https://github.com/D4Vinci/Scrapling) is licensed under BSD-3-Clause.
