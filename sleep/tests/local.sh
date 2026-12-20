#!/bin/bash
# Called with bash, from sleep/. The fixtures operate only on a temporary local server.
set -euo pipefail
export KHAABAN_ORIGIN=http://127.0.0.1:8085
export KHAABAN_FIXTURE=1
export KHAABAN_DATA="$(mktemp -d)"
export SITE=$KHAABAN_ORIGIN
export CHROME="${CHROME:-/usr/bin/google-chrome}"
export SHOTS="${SHOTS:-$KHAABAN_DATA/shots}"
unset QA_PROXY NO_ACCOUNT
test -s public/catalog.json
test -f public/bold.woff2
test -f public/sound/n0.mp3
node tests/core.test.mjs
python3 api/test_server.py
python3 -u api/server.py >"$KHAABAN_DATA/server.log" 2>&1 &
server=$!
export KHAABAN_TEST_SERVER="$server"
trap 'kill -CONT "$server" 2>/dev/null || true; kill "$server" 2>/dev/null || true' EXIT
for i in {1..20};do
 if curl --silent --fail "$SITE/api/health";then break;fi
 sleep 0.4
done
kill -0 "$server"
test -f "$KHAABAN_DATA/db.sqlite"
python3 -u tests/flows.py
python3 -u tests/journey_local.py
python3 -u tests/admin_local.py
echo "Local test evidence at $SHOTS"
