#!/usr/bin/env bash
# After a deploy and `provision`: check that the feed answers and that Terminus re-rendered the dashboard screen in
# the last 2 minutes. Run it on the host, from the deploy folder. It reads the screen's age straight from the database,
# so it needs no Terminus login. Last, it prints when after the minute the latest render finished. A render that ends
# after about :25 crowds the Kindle's :30 fetch (feature/kindle-sync).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
# shellcheck source=/dev/null
source .env
set +a

if ! docker compose exec -T web curl -fsS --max-time 10 http://dashboard-feed:8080/health > /dev/null; then
  echo "FAIL: the feed's /health does not answer (docker compose logs dashboard-feed)" >&2
  exit 1
fi
echo "ok: the feed's /health answers"

# Seconds since the screen was last rendered, then the second of the minute that render finished at. Terminus keeps
# one screen per model: the Kindle's is the one for the landscape model provision makes.
query="select extract(epoch from now() - s.updated_at)::int, extract(second from s.updated_at)::int
  from screen s join model m on m.id = s.model_id
  where s.name = 'extension-dashboard' and m.name = 'pi_trmnl_kindle_landscape'"
row=$(docker compose exec -T database psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -F ' ' -c "$query")
if [ -z "$row" ]; then
  echo "FAIL: Terminus has no extension-dashboard screen for the landscape model: run provision first" >&2
  exit 1
fi
read -r age second <<< "$row"
if [ "$age" -gt 120 ]; then
  echo "FAIL: the dashboard screen was last rendered ${age}s ago (docker compose logs worker)" >&2
  exit 1
fi
echo "ok: the dashboard screen was rendered ${age}s ago, finishing at :$(printf '%02d' "$second")"
if [ "$second" -gt 25 ]; then
  echo "warning: renders finish after :25, close to the Kindle's :30 fetch" >&2
fi
