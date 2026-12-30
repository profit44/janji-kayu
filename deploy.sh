#!/usr/bin/env bash
# Deploy Janji Kayu to a Fly.io Sprite.
#
#   ./deploy.sh                 # sprite name "janji-kayu"
#   SPRITE=my-name ./deploy.sh
#
# Needs: flyctl >= 0.5.34 logged in (fly auth login), and the managed OpenRouter
# connector enabled for the org with access granted to this Sprite.
set -euo pipefail
export PATH="$HOME/.fly/bin:$PATH"
SPRITE="${SPRITE:-janji-kayu}"
ORG_FLAG=()
[ -n "${FLY_ORG:-}" ] && ORG_FLAG=(-o "$FLY_ORG")
cd "$(dirname "$0")"

echo "==> Checking login"
fly auth whoami

echo "==> Running tests"
python3 -m unittest discover -s tests

echo "==> Creating Sprite $SPRITE if needed"
if ! fly sprites list "${ORG_FLAG[@]}" 2>/dev/null | grep -qw "$SPRITE"; then
  fly sprites create "${ORG_FLAG[@]}" "$SPRITE" --skip-console --max-cpus 1 --max-ram-gb 1 --idle-timeout 30s
fi

echo "==> Packing"
TMP=$(mktemp -d)
tar --exclude='data/*.sqlite3*' --exclude='media' --exclude='__pycache__' --exclude='.git' \
    -czf "$TMP/janji.tgz" server.py janji static data/pricebook.json tools deploy.sh README.md
fly sprites exec "${ORG_FLAG[@]}" -s "$SPRITE" -- mkdir -p /home/sprite/janji-kayu
fly sprites file push "${ORG_FLAG[@]}" -s "$SPRITE" "$TMP/janji.tgz" /tmp/janji.tgz
fly sprites exec "${ORG_FLAG[@]}" -s "$SPRITE" -- sh -c "tar -xzf /tmp/janji.tgz -C /home/sprite/janji-kayu && chown -R sprite:sprite /home/sprite/janji-kayu && chmod -R u+rwX /home/sprite/janji-kayu"

echo "==> Registering the web service on port 8080"
fly sprites services register "${ORG_FLAG[@]}" -s "$SPRITE" http --port 8080 --cwd /home/sprite/janji-kayu \
  --description "Janji Kayu web + API" -- python3 server.py
fly sprites services restart "${ORG_FLAG[@]}" -s "$SPRITE" http || true

echo "==> Morning brief automation, 07:00 Asia/Jakarta"
fly sprites automations create "${ORG_FLAG[@]}" -s "$SPRITE" morning-brief \
  --cron '0 7 * * *' --timezone Asia/Jakarta --exec --after sleep_if_woken \
  -- sh -c "cd /home/sprite/janji-kayu && python3 server.py --brief" || echo "   (automation not created; create it in the dashboard)"

echo "==> Making the URL public (judges need a public demo)"
fly sprites config update "${ORG_FLAG[@]}" -s "$SPRITE" --url-auth public

echo "==> Checking connectors visible to the Sprite"
fly sprites connectors list "${ORG_FLAG[@]}" -s "$SPRITE" | sed -n '/Available to set up/q;p' || true

URL=$(fly sprites url "${ORG_FLAG[@]}" -s "$SPRITE" | grep -o 'https://[^ ]*' | head -1)
echo "==> URL: $URL"
sleep 3
curl -fsS "$URL/api/health" && echo
curl -fsS "$URL/api/status" && echo
