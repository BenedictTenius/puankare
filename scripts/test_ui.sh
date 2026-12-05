#!/bin/sh
set -eu
project="registr-test-$(python3 -c 'from uuid import uuid4; print(uuid4().hex[:12])')"
export REGISTR_WEB_PORT=0 REGISTR_API_PORT=0
# Let Docker assign a free port, then configure the public URL carried in customer links.
docker compose -p "$project" config --quiet
cleanup() { docker compose -p "$project" down -v >/dev/null; }
trap cleanup EXIT
docker compose -p "$project" up -d --wait --no-build web worker
REGISTR_PUBLIC_API_URL="http://$(docker compose -p "$project" port api 8000)"
export REGISTR_PUBLIC_API_URL
# Pin the port when Compose recreates the API with its final public origin.
REGISTR_API_PORT=${REGISTR_PUBLIC_API_URL##*:}
export REGISTR_API_PORT
docker compose -p "$project" up -d --wait --no-build api worker
REGISTR_WEB_URL="http://$(docker compose -p "$project" port web 3000)"
export REGISTR_WEB_URL
export REGISTR_BROWSER_CHANNEL="${REGISTR_BROWSER_CHANNEL-chrome}"
uv run --with playwright==1.65.2 python scripts/browser_smoke.py
uv run --with playwright==1.65.2 python scripts/import_browser_smoke.py
uv run --with playwright==1.65.2 python scripts/knowledge_browser_smoke.py
uv run --with playwright==1.65.2 python scripts/finance_browser_smoke.py
uv run --with playwright==1.65.2 python scripts/campaign_browser_smoke.py
