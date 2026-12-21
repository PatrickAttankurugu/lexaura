# Deploying LEXAURA

The hosted API (`api-lexaura.patrickattankurugu.com`) runs this way: one VM, Docker Compose, nginx in
front. Paths and hostnames below are examples, so adjust them to the server.

The backend serves the API and the frontend from one process, so a single VM is a complete demo.
A separate static frontend (Vercel) is optional.

## What it needs

| Resource | Need | Why |
|---|---|---|
| RAM | 2 GB minimum, 4 GB comfortable | Two small transformer models (an estimate of about 0.5 GB with torch on CPU), Qdrant, and upload sessions |
| Disk | 10 GB | The image holds CPU torch and both models (a few GB, not measured here) plus the Qdrant volume |
| CPU | 2 vCPU | First start embeds the corpus (about 6,000 passages, roughly ten minutes on 2 vCPU) |
| Ports | 80 and 443 open | nginx in front of the app container |
| Secrets | `ANTHROPIC_API_KEY` (optional), `ADMIN_API_KEY` | Without a Claude key, answers are extractive (quoted passages) |

Examples that fit: a 2 vCPU / 4 GB VM on any cloud. On a 2 GB VM add a swap file (step 1).

## Option A: one Linux VM with Docker Compose (recommended)

Written for Ubuntu 22.04 or 24.04. Replace `lexaura.example.com` with the real hostname.

### 1. Prepare the VM (once)

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 nginx git
sudo usermod -aG docker "$USER" && newgrp docker

# Only on a 2 GB VM: add 2 GB of swap so the first ingestion does not run out of memory.
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 2. Clone and configure (once)

```bash
sudo mkdir -p /opt/lexaura && sudo chown "$USER" /opt/lexaura
git clone https://github.com/PatrickAttankurugu/lexaura.git /opt/lexaura
cd /opt/lexaura
cp .env.example .env
```

Edit `.env`:

```
ANTHROPIC_API_KEY=...         # optional; leave empty for extractive answers
ANTHROPIC_MODEL=claude-sonnet-5-5
RATE_LIMIT_LLM=10/minute;100/day   # per visitor, on endpoints that call the model
LLM_DAILY_CAP=500             # LLM calls per UTC day for the whole server; 0 disables
ADMIN_API_KEY=<a long random string>
ALLOWED_ORIGINS=*             # or the frontend origin if it is hosted on Vercel
```

`QDRANT_PATH` in `.env` is ignored: compose sets it empty so the app uses the Qdrant container.

### 3. nginx and TLS (once)

```bash
sudo cp /opt/lexaura/nginx/lexaura.conf /etc/nginx/sites-available/lexaura
sudo sed -i 's/server_name _;/server_name lexaura.example.com;/' /etc/nginx/sites-available/lexaura
sudo ln -sf /etc/nginx/sites-available/lexaura /etc/nginx/sites-enabled/lexaura
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx

# Point the DNS A record for lexaura.example.com at the VM's IP first, then:
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d lexaura.example.com
```

### 4. Start it

```bash
cd /opt/lexaura && ./scripts/deploy.sh
```

The script pulls, builds, starts both containers and waits until `/health` reports `ok`. The first
start ingests and embeds the corpus, so expect about ten minutes.

### 5. Check it

```bash
curl -s https://lexaura.example.com/health
curl -s -X POST https://lexaura.example.com/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "When must a suspicious transaction report be filed in Ghana?", "jurisdiction": "ghana"}'
```

Open `https://lexaura.example.com` in a browser: the status dot should read **Live**.

### Updating

Push to GitHub from your machine, then on the VM:

```bash
cd /opt/lexaura && ./scripts/deploy.sh
```

Never copy files to the server by hand.

## Option B: the frontend on Vercel, the API on the VM

Use this only if the frontend should live on its own domain.

1. Deploy the API as in Option A, on a hostname such as `api.lexaura.example.com`.
2. In `.env` on the VM, set `ALLOWED_ORIGINS=https://lexaura.example.com` and run `./scripts/deploy.sh`.
3. In the Vercel project, set the environment variable `LEXAURA_API_BASE=https://api.lexaura.example.com`.
   The build runs `node scripts/write_frontend_config.mjs`, which writes it into `frontend/config.js`.
4. Redeploy on Vercel.

With `LEXAURA_API_BASE` unset, the Vercel site calls its own origin, finds no API, and replays the
recorded demo answers. No backend address is hardcoded anywhere.

## Option C: a free single-container host (not tested)

A Hugging Face Docker Space (free CPU tier, 16 GB RAM) can run the image alone, with Qdrant
embedded. Set these Space variables: `PORT=7860`, `QDRANT_PATH=/tmp/qdrant`, `ENVIRONMENT=production`,
and the secrets `ANTHROPIC_API_KEY` and `ADMIN_API_KEY`. Caveats: the index lives in `/tmp`, so every
restart re-ingests (about ten minutes), and the Space sleeps when idle. This path has not been run.

## Operational notes

- **Upload mode** keeps visitors' files in the app container's memory, never on disk. Each session is
  capped at 5 files of 5 MB and expires after an hour. Set `UPLOADS_ENABLED=false` to turn it off.
- **Spend protection.** Endpoints that can call the model (query, stream, compare, session query) carry a
  per-visitor limit (`RATE_LIMIT_LLM`, default 10 a minute and 100 a day) on top of `RATE_LIMIT_QUERY`,
  and the server stops calling the model after `LLM_DAILY_CAP` calls in a UTC day (default 500). Cached
  answers and abstentions make no model call. Past the cap the app answers extractively and says so;
  comparison returns 429. The cap is per process; the compose file runs one. Set a monthly spend limit
  in the Anthropic Console as well.
- **Provider.** Claude is the default (`LLM_PROVIDER=anthropic`). `LLM_PROVIDER=gemini` with
  `GOOGLE_API_KEY` still works.
- **Logs:** `docker compose logs -f app`.
- **Re-ingest** (after changing the corpus):
  `curl -X POST "https://lexaura.example.com/api/ingest?force=true" -H "X-API-Key: $ADMIN_API_KEY"`.
