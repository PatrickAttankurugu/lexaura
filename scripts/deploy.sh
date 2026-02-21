#!/bin/bash
set -e

echo "=== LEXAURA Deployment Script ==="
echo "Target: DigitalOcean Droplet (Ubuntu 22.04)"

# Step 1: System setup
echo "[1/7] Installing system dependencies..."
apt-get update -qq
apt-get install -y docker.io docker-compose nginx certbot python3-certbot-nginx curl

# Step 2: Start Docker
systemctl start docker
systemctl enable docker

# Step 3: Clone/update code
echo "[2/7] Setting up application..."
mkdir -p /opt/lexaura
cd /opt/lexaura

# Step 4: Set up env
echo "[3/7] Configuring environment..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Edit /opt/lexaura/.env with your ANTHROPIC_API_KEY before continuing"
    echo "Run: nano /opt/lexaura/.env"
    exit 1
fi

# Step 5: Build and start
echo "[4/7] Building Docker containers..."
docker-compose build
docker-compose up -d

# Step 6: Wait for containers, then run ingestion
echo "[5/7] Waiting for services to start..."
sleep 15

echo "[6/7] Running document ingestion pipeline..."
docker-compose exec app python scripts/ingest.py

# Step 7: Setup Nginx
echo "[7/7] Configuring Nginx..."
cp nginx/lexaura.conf /etc/nginx/sites-available/lexaura
ln -sf /etc/nginx/sites-available/lexaura /etc/nginx/sites-enabled/
nginx -t
systemctl reload nginx

echo ""
echo "=== DEPLOYMENT COMPLETE ==="
echo "LEXAURA is running at http://$(curl -s ifconfig.me)"
echo "API docs: http://$(curl -s ifconfig.me)/docs"
echo ""
echo "Next steps:"
echo "1. Point your domain to $(curl -s ifconfig.me)"
echo "2. Run: certbot --nginx -d yourdomain.com"
