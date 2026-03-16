# Scrapling Dashboard — Step-by-Step Install Guide

---

## Prerequisites

Before you start, make sure you have these installed on your **local machine**.

### 1. Install Docker Desktop

**macOS:**
```bash
# Option A: Download from https://www.docker.com/products/docker-desktop/
# Option B: Homebrew
brew install --cask docker
```

**Windows:**
```
Download Docker Desktop from https://www.docker.com/products/docker-desktop/
Run the installer → restart your PC → launch Docker Desktop
```

**Linux (Ubuntu/Debian):**
```bash
sudo apt update
sudo apt install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
```

### 2. Verify Docker is running

```bash
docker --version          # Should show Docker version 24+
docker compose version    # Should show Docker Compose v2+
```

If `docker compose` doesn't work, you may need to start Docker Desktop (macOS/Windows) or run `sudo systemctl start docker` (Linux).

---

## Part A: Local Installation

### Step 1 — Download and extract the project

```bash
# If you have the tar.gz:
tar xzf scrapling-dashboard.tar.gz
cd scrapling-dashboard

# Or if you have the folder already:
cd scrapling-dashboard
```

Verify you see this structure:
```
scrapling-dashboard/
├── docker-compose.yml
├── .env.example
├── deploy-vps.sh
├── backend/
│   ├── Dockerfile
│   ├── app.py
│   └── requirements.txt
├── frontend/
│   └── index.html
└── nginx/
    └── default.conf
```

### Step 2 — Create environment file

```bash
cp .env.example .env
```

For **local use only**, the defaults are fine. If you plan to expose the API externally, edit `.env`:
```bash
nano .env
# Change this line:
API_TOKEN=your-secret-token-here
```

### Step 3 — Build the Docker containers

```bash
docker compose up --build
```

**What this does:**
- Downloads the official `pyd4vinci/scrapling` Docker image (~2-3 GB)
- Installs FastAPI, uvicorn, and browser dependencies
- Runs `scrapling install` to set up Chromium for StealthyFetcher
- Starts the API server on port 8000
- Starts Nginx on port 3000 to serve the dashboard

**First build takes 5-10 minutes** depending on your internet speed. Subsequent starts are fast.

You'll see output like:
```
scrapling-api  | INFO:     Uvicorn running on http://0.0.0.0:8000
scrapling-ui   | /docker-entrypoint.sh: Configuration complete; ready for start up
```

### Step 4 — Open the dashboard

```
http://localhost:3000
```

You should see:
- The Scrapling Control header with a green "Connected" indicator
- LOCAL/VPS toggle (set to LOCAL by default)
- Sidebar with the scrape job form
- Tasks, Logs, and Results tabs

### Step 5 — Test with a quick scrape

1. In the sidebar, enter:
   - **Target URL:** `https://quotes.toscrape.com`
   - **CSS Selector:** `.quote`
   - **Fetcher:** StealthyFetcher
2. Click **▶ Start Locally**
3. Click the new job row in the Tasks tab to see live logs
4. When complete, click **JSON** to view results, or **CSV** to download

### Step 6 — Stop the dashboard

```bash
# If running in foreground, press Ctrl+C

# Or to stop from another terminal:
docker compose down
```

To run in the **background** (detached):
```bash
docker compose up -d

# View logs:
docker compose logs -f

# Stop:
docker compose down
```

---

## Part B: VPS Installation (for overnight/long-running jobs)

### Step 1 — Provision a VPS

You need a VPS with:
- **Ubuntu 22.04 or 24.04** (recommended)
- **4 GB RAM minimum** (StealthyFetcher runs Chromium)
- **Docker installed** (see prerequisites above)
- **SSH access** configured with your key

Your default VPS is pre-configured as `187.77.204.76`.

### Step 2 — Install Docker on the VPS

SSH into your VPS and run:
```bash
ssh root@187.77.204.76

# Install Docker
curl -fsSL https://get.docker.com | sh

# Verify
docker --version
docker compose version
```

### Step 3 — Deploy with the included script

From your **local machine** (not the VPS):
```bash
cd scrapling-dashboard
chmod +x deploy-vps.sh
./deploy-vps.sh root@187.77.204.76
```

This script:
1. Creates `/opt/scrapling-dashboard` on the VPS
2. Syncs all project files via rsync
3. Copies your `.env` if it exists
4. Runs `docker compose up --build -d` on the VPS

### Step 4 — Set a secure API token on the VPS

```bash
ssh root@187.77.204.76
cd /opt/scrapling-dashboard
nano .env
```

Change:
```
API_TOKEN=a-strong-random-token-here
```

Then restart:
```bash
docker compose down && docker compose up -d
```

### Step 5 — Secure the VPS with a firewall

```bash
ssh root@187.77.204.76

# Install UFW
sudo apt install -y ufw

# Allow SSH (don't lock yourself out!)
sudo ufw allow 22

# Allow port 8000 only from your home IP
# Replace YOUR_HOME_IP with your actual IP (check: curl ifconfig.me)
sudo ufw allow from YOUR_HOME_IP to any port 8000

# Enable
sudo ufw enable
sudo ufw status
```

### Step 6 — Connect your local dashboard to the VPS

1. Open your local dashboard at `http://localhost:3000`
2. Click the **LOCAL/VPS toggle** in the header → switch to **VPS**
3. The VPS Connection panel appears in the sidebar
4. **Default VPS** is already selected showing `187.77.204.76:8000`
5. Enter your **API bearer token** (the one you set in `.env` on the VPS)
6. The header should show a green "Connected (187.77.204.76)"

To use a **different VPS**:
1. Click **Custom IP** in the VPS Connection panel
2. Enter the IP:port of your other server
3. Enter its API token

### Step 7 — Submit a VPS job

1. With VPS mode active, fill in the scrape job form as normal
2. Click **⬆ Send to VPS**
3. The job runs on the remote server — close your laptop if needed
4. Reconnect later, toggle back to VPS, and check results

---

## Part C: Optional Enhancements

### Add HTTPS with Caddy (recommended for VPS)

```bash
ssh root@187.77.204.76

# Install Caddy
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install caddy

# Configure reverse proxy
cat > /etc/caddy/Caddyfile << 'EOF'
scraper.yourdomain.com {
    reverse_proxy localhost:8000
}
EOF

sudo systemctl restart caddy
```

Then in the dashboard, use `scraper.yourdomain.com` as the Custom VPS host instead of the IP.

### Add residential proxy rotation

In the dashboard sidebar:
1. Check the **Proxy** checkbox
2. Enter your proxy URL: `http://username:password@proxy-host:port`
3. This protects both your local IP and VPS IP from being blocked

Recommended providers (Scrapling project sponsors): DataImpulse, BirdProxies, Evomi, Decodo.

### Persist jobs across restarts (upgrade to SQLite)

The default setup stores jobs in memory — they're lost when the container restarts. For production, replace the in-memory dict in `backend/app.py` with SQLite:

```bash
# On your machine, edit backend/app.py
# Replace the jobs dict with SQLite calls
# Or add Redis as a service in docker-compose.yml
```

---

## Troubleshooting

### "Cannot connect to the Docker daemon"
```bash
# macOS/Windows: Open Docker Desktop app
# Linux:
sudo systemctl start docker
sudo usermod -aG docker $USER   # then log out and back in
```

### Build fails at "scrapling install"
The Scrapling image needs shared memory for Chromium. The `docker-compose.yml` already sets `shm_size: "2gb"`. If you still see browser crashes, increase it:
```yaml
shm_size: "4gb"
```

### Dashboard shows "Offline" indicator
```bash
# Check if backend is running:
docker compose ps
docker compose logs backend

# Test API directly:
curl http://localhost:8000/api/health
# Should return: {"status":"ok","scrapling":true}
```

### VPS connection fails
```bash
# Test from your local machine:
curl http://187.77.204.76:8000/api/health

# If that fails, check:
# 1. Docker is running on VPS: ssh root@187.77.204.76 "docker compose ps"
# 2. Firewall allows port 8000: ssh root@187.77.204.76 "ufw status"
# 3. Correct token in the dashboard
```

### Port already in use
```bash
# Find what's using port 8000 or 3000:
lsof -i :8000
lsof -i :3000

# Change ports in docker-compose.yml if needed:
ports:
  - "9000:8000"   # Map to port 9000 instead
```

### CSV download is empty
Make sure the job is completed (green status). Click **JSON** first to load results into the viewer, then click **⬇ CSV**. Or use the **CSV** button directly on the task row.

---

## Quick Reference Commands

```bash
# Start locally (foreground, see logs)
docker compose up --build

# Start locally (background)
docker compose up -d

# Stop
docker compose down

# View logs
docker compose logs -f
docker compose logs backend    # backend only

# Rebuild after code changes
docker compose up --build -d

# Deploy to VPS
./deploy-vps.sh root@187.77.204.76

# SSH into VPS to check status
ssh root@187.77.204.76 "cd /opt/scrapling-dashboard && docker compose ps"

# Pull latest Scrapling image
docker pull pyd4vinci/scrapling:latest
docker compose up --build -d
```
