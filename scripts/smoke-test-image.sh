#!/usr/bin/env bash
# SC2329: cleanup and the checks are called indirectly, through trap and check.
# shellcheck disable=SC2329
#
# Smoke-test a built dashboard-feed image through its docker-compose.yml service:
#   scripts/smoke-test-image.sh docker.io/<user>/pi-trmnl-dashboard-feed:<tag>
#
# The image must already be built locally under the name the compose service uses. The service runs
# alone, in its own compose project, against a placeholder config.yml in a temporary folder, and never
# calls an upstream API. The service has a fixed container name, so stop a running dashboard-feed first.
set -euo pipefail
cd "$(dirname "$0")/.."

image=${1:?usage: $0 docker.io/<user>/pi-trmnl-dashboard-feed:<tag>}
if [[ ! $image =~ ^docker\.io/([^/]+)/pi-trmnl-dashboard-feed:(.+)$ ]]; then
  echo "$image is not named docker.io/<user>/pi-trmnl-dashboard-feed:<tag>" >&2
  exit 2
fi
export DOCKERHUB_USERNAME=${BASH_REMATCH[1]} DASHBOARD_FEED_VERSION=${BASH_REMATCH[2]}

DASHBOARD_FEED_ROOT=$(mktemp -d)
export DASHBOARD_FEED_ROOT
mkdir "$DASHBOARD_FEED_ROOT/config"
# A complete config with placeholder values: config.yml.template holds only the keys, for setup to build on.
cat >"$DASHBOARD_FEED_ROOT/config/config.yml" <<'CONFIG'
tfl:
    app_key: <placeholder>
rail:
    api_key: <placeholder>
schedule:
    refresh_seconds: 60
boards: []
bus_stops: []
weather:
    postcode: ZZ1 1ZZ
    days: 5
timezone: Europe/London
CONFIG
# The container runs as uid 1000, which need not own these files.
chmod 755 "$DASHBOARD_FEED_ROOT" "$DASHBOARD_FEED_ROOT/config"
chmod 644 "$DASHBOARD_FEED_ROOT/config/config.yml"

compose=(docker compose --env-file .env.example --project-name dashboard-feed-smoke)
cleanup() {
  "${compose[@]}" down --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$DASHBOARD_FEED_ROOT"
}
trap cleanup EXIT

"${compose[@]}" up --detach --no-deps --pull never dashboard-feed
# --all: a container that crashed at start is still found, so its logs can be shown.
container=$("${compose[@]}" ps --all --quiet dashboard-feed)

health=starting
for _ in $(seq 90); do
  health=$(docker inspect --format '{{.State.Health.Status}}' "$container")
  [[ $health == starting ]] || break
  sleep 1
done
if [[ $health != healthy ]]; then
  echo "FAIL: dashboard-feed answers its health check (status: $health)"
  "${compose[@]}" logs dashboard-feed
  exit 1
fi
echo "PASS: dashboard-feed answers its health check"

failed=0
check() {
  local scenario=$1
  shift
  if "$@"; then
    echo "PASS: $scenario"
  else
    echo "FAIL: $scenario"
    failed=1
  fi
}

runs_as_uid_1000() {
  [[ $("${compose[@]}" exec -T dashboard-feed id -u) == 1000 ]]
}

limited_to_128_mb() {
  [[ $(docker inspect --format '{{.HostConfig.Memory}}' "$container") == $((128 * 1024 * 1024)) ]]
}

only_config_mounted_read_only() {
  [[ $(docker inspect --format '{{range .Mounts}}{{.Destination}}:{{.RW}} {{end}}' "$container") == "/config:false " ]]
}

publishes_no_host_port() {
  [[ -z $(docker port "$container") ]]
}

resolves_london_from_image() {
  "${compose[@]}" exec -T dashboard-feed python -c 'from zoneinfo import ZoneInfo; ZoneInfo("Europe/London")'
}

offers_the_lookup_commands() {
  local help
  help=$("${compose[@]}" run --rm --no-deps dashboard-feed --help)
  [[ $help == *find-stop* && $help == *find-station* ]]
}

returns_freed_memory() {
  local settings
  # The feed is the one child of the container's init process; exec's own environment is not the feed's.
  # shellcheck disable=SC2016  # expanded in the container
  settings=$("${compose[@]}" exec -T dashboard-feed sh -c \
    'read -r feed _ </proc/1/task/1/children; tr "\0" "\n" <"/proc/$feed/environ"' | grep '^MALLOC_' | sort)
  [[ $settings == $'MALLOC_ARENA_MAX=1\nMALLOC_MMAP_THRESHOLD_=131072' ]]
}

check "it runs as uid 1000" runs_as_uid_1000
check "it is limited to 128 MB" limited_to_128_mb
check "the feed returns freed memory: one allocator pool, a fixed 128 KB threshold" returns_freed_memory
check "only its config folder is mounted, read-only at /config" only_config_mounted_read_only
check "it publishes no host port" publishes_no_host_port
check "it resolves Europe/London from time zone data in the image" resolves_london_from_image
check "it offers find-stop and find-station through compose run" offers_the_lookup_commands
exit "$failed"
