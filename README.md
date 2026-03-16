# 🕷️ Scrapling Dashboard

**A Docker-based control panel for [Scrapling](https://github.com/D4Vinci/Scrapling) — run scrape jobs locally or on a VPS with one toggle.**

Built with FastAPI + React. No build step. No dependencies beyond Docker.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Powered by Scrapling](https://img.shields.io/badge/Powered%20by-Scrapling-6366f1)](https://github.com/D4Vinci/Scrapling)
[![Docker Ready](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

---

## What It Does

This dashboard wraps Scrapling's powerful scraping engine in a web UI you can run on your machine (or a VPS) with `docker compose up`. You get:

- **Task cards with live progress** — pages scraped, items found, elapsed time, and ETA countdown
- **LOCAL ↔ VPS toggle** — switch between your machine and a remote server in one click
- **Inline results viewer** — JSON, CSV, and table views expand below each task
- **One-click CSV export** — download results without leaving the Tasks tab
- **Live log streaming** — WebSocket-powered real-time output from Scrapling
- **VPS diagnostics** — API health, Docker status, memory, and active jobs at a glance
- **All four Scrapling fetchers** — StealthyFetcher (anti-bot), DynamicFetcher (JS), Fetcher (HTTP), AsyncFetcher (concurrent)
- **Proxy rotation support** — configure rotating residential proxies per-job
- **Adaptive scraping** — Scrapling's smart element tracking survives website redesigns

```
┌─────────────────────────────────────────────────────┐
│  Browser (localhost:3000)                           │
│  ┌───────────┐  ┌────────────────────────────────┐  │
│  │  Sidebar   │  │                                │  │
│  │  ─────────│  │  Task cards with progress bars │  │
│  │  [LOCAL|VPS]│  │  ▸ View → inline JSON/CSV/Table│  │
│  │  Default:   │  │  ⬇ CSV one-click download     │  │
│  │  VPS IP     │  │  Live log streaming            │  │
│  │  or Custom  │  │                                │  │
│  │  ─────────│  │                                │  │
│  │  Job config │  │                                │  │
│  │  [Start]   │  │                                │  │
│  └───────────┘  └────────────────────────────────┘  │
└──────────┬──────────────────────────────────────────┘
           │  REST + WebSocket
           ▼
┌──────────────────────┐     ┌──────────────────────┐
│  LOCAL Docker         │ OR  │  VPS Docker           │
│  (localhost:8000)     │     │  (your-vps-ip:8000)   │
│  FastAPI + Scrapling  │     │  FastAPI + Scrapling   │
│  StealthyFetcher      │     │  StealthyFetcher       │
│  ProxyRotator         │     │  ProxyRotator          │
└──────────────────────┘     └──────────────────────┘
```

---

## Quick Start

```bash
git clone https://github.com/YOUR_USERNAME/scrapling-dashboard.git
cd scrapling-dashboard
cp .env.example .env
docker compose up --build
```

Open **http://localhost:3000** — that's it.

First build takes 5–10 minutes (pulls the Scrapling Docker image + installs Chromium). After that, starts in seconds.

> For detailed step-by-step instructions including Docker installation, VPS setup, firewall config, and troubleshooting, see **[INSTALL.md](INSTALL.md)**.

---

## How the VPS Toggle Works

The dashboard can send jobs to a remote server for long-running overnight crawls.

### 1. Set a token on your VPS

The API token is a password **you create** to protect your VPS endpoint. Pick any strong string:

```bash
# On your VPS, in /opt/scrapling-dashboard/.env
API_TOKEN=sk-scrapling-8f3a2b7c9d1e4f5a
```

For **local-only use, no token is needed** — auth is automatically skipped when the token is the default value.

### 2. Deploy to VPS

```bash
chmod +x deploy-vps.sh
./deploy-vps.sh root@your-vps-ip
```

### 3. Connect from the dashboard

1. Toggle **LOCAL → VPS** in the header
2. Your default VPS IP is pre-configured (or click **Custom IP** to enter another)
3. Paste your token in the **API bearer token** field
4. Submit jobs — they run on the VPS even if you close your laptop

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Health check |
| `POST` | `/api/jobs` | Submit a scrape job |
| `POST` | `/api/spiders` | Submit a multi-page crawl |
| `GET` | `/api/jobs` | List all jobs |
| `GET` | `/api/jobs/{id}` | Job status + progress |
| `GET` | `/api/jobs/{id}/results?format=json` | Results (json or csv) |
| `DELETE` | `/api/jobs/{id}` | Delete a job |
| `WS` | `/ws/jobs/{id}/logs` | Live log stream |

### Quick example

```bash
curl -X POST http://localhost:8000/api/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://quotes.toscrape.com",
    "selectors": ".quote",
    "fetcher": "stealthy",
    "headless": true
  }'
```

---

## Project Structure

```
scrapling-dashboard/
├── docker-compose.yml        # Orchestrates backend + frontend
├── .env.example              # Environment template (copy to .env)
├── deploy-vps.sh             # One-command VPS deploy script
├── INSTALL.md                # Detailed installation guide
├── backend/
│   ├── Dockerfile            # Based on pyd4vinci/scrapling
│   ├── app.py                # FastAPI wrapping Scrapling
│   └── requirements.txt
├── frontend/
│   └── index.html            # React SPA (no build step needed)
└── nginx/
    └── default.conf          # Reverse proxy + WebSocket support
```

---

## Fetcher Guide

| Fetcher | Use Case | Anti-bot | Speed |
|---------|----------|----------|-------|
| **StealthyFetcher** | Cloudflare, Turnstile, protected sites | ★★★★★ | ★★★ |
| **DynamicFetcher** | JS-heavy SPAs, client-rendered pages | ★★★ | ★★★ |
| **Fetcher** | Simple HTTP, static pages | ★★ | ★★★★★ |
| **AsyncFetcher** | High-volume concurrent scraping | ★★ | ★★★★★ |

## When to Use LOCAL vs VPS

| Scenario | Recommendation |
|----------|---------------|
| Development / testing selectors | LOCAL |
| Quick scrapes (< 100 pages) | LOCAL |
| Sites with aggressive anti-bot | LOCAL + residential proxy |
| Overnight crawls (1000+ pages) | VPS |
| Scheduled recurring jobs | VPS |
| Scraping from a specific region | VPS in target region + proxy |

---

## Extending

- **Persistence** — Replace the in-memory job store in `app.py` with SQLite or Redis
- **Scheduling** — Add APScheduler or cron for recurring spiders
- **Notifications** — POST to Slack/Discord webhooks on job completion
- **Auth UI** — Add a login page if exposing the VPS publicly
- **HTTPS** — Use Caddy as a reverse proxy for automatic TLS (see [INSTALL.md](INSTALL.md))

---

## Credits & Acknowledgments

### Scrapling

This project is a UI wrapper around **[Scrapling](https://github.com/D4Vinci/Scrapling)** by [Karim Shoair (D4Vinci)](https://github.com/D4Vinci). Scrapling is an adaptive web scraping framework that handles everything from single requests to full-scale crawls, with built-in anti-bot bypass, smart element tracking, and proxy rotation.

- **Scrapling GitHub**: [github.com/D4Vinci/Scrapling](https://github.com/D4Vinci/Scrapling)
- **Scrapling Docs**: [scrapling.readthedocs.io](https://scrapling.readthedocs.io)
- **Scrapling License**: BSD-3-Clause
- **Scrapling Discord**: [discord.gg/EMgGbDceNQ](https://discord.gg/EMgGbDceNQ)

### Dashboard

This dashboard was designed and built with the assistance of **[Claude](https://claude.ai)** by Anthropic, iteratively scaffolding the FastAPI backend, React frontend, Docker configuration, and VPS deployment tooling.

### Core Dependencies

- [FastAPI](https://fastapi.tiangolo.com/) — REST + WebSocket API
- [Scrapling](https://github.com/D4Vinci/Scrapling) — Web scraping engine
- [Nginx](https://nginx.org/) — Reverse proxy
- [Docker](https://www.docker.com/) — Containerization

---

## License

This dashboard is [MIT licensed](LICENSE). Scrapling itself is [BSD-3-Clause](https://github.com/D4Vinci/Scrapling/blob/main/LICENSE).

---

## Contributing

Contributions welcome! Please open an issue first to discuss what you'd like to change.

1. Fork the repo
2. Create a feature branch (`git checkout -b feature/my-feature`)
3. Commit changes (`git commit -am 'Add my feature'`)
4. Push (`git push origin feature/my-feature`)
5. Open a Pull Request
