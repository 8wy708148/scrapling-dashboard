# Scrapling Dashboard for BW

This fork provides the Scrapling task service for BW Workbench. In BW Workbench, open **Scrapling** after **RAG** to submit a URL with a CSS selector, choose HTTP or browser rendering, inspect live logs, and export results as CSV or JSON. To follow pagination within the same site, add the selector for the next-page link and a page limit.

BW Workbench hosts the React page and routes `/api/scrapling/jobs` to this service. The service uses Scrapling 0.5.2 and SQLite. The BW Compose project mounts its `scrapling_dashboard` volume at `/data`, preserving tasks, logs, and results across service restarts. The service has no published host port.

Build and run from the `bw-family` directory with the local `scrapling:local` image available.

```sh
docker compose up -d --build --wait workbench scrapling-dashboard
```

The dashboard is at `http://127.0.0.1:8770/scrapling` when BW Workbench uses its default port.

Based on [victorkjung/scrapling-dashboard](https://github.com/victorkjung/scrapling-dashboard), licensed under MIT. The [Scrapling library](https://github.com/D4Vinci/Scrapling) is licensed under BSD-3-Clause.
