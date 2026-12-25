#!/bin/bash
# Development run: the companion and its settings page together, both with .hotkey-companion.cfg.
# Stop it with Ctrl+C.
#
#   scripts/launch-dev.sh
#
# The page is on http://127.0.0.1:8098/server/hotkey_companion (HC_WEB_PORT picks another port) and is rebuilt
# on every change in web/src: reload the browser. The companion restarts by itself when its config (saved on the
# page or by hand) or its code changes. Only the page: python3 scripts/web-dev.py

set -euo pipefail
cd "$(dirname -- "$(readlink -f -- "$0")")/.."

CONFIG=".hotkey-companion.cfg"
VENV=".HotkeyCompanion-env"
REQUIREMENTS="scripts/companion-requirements.txt"

if [ ! -f "$CONFIG" ]; then
    cp example.cfg "$CONFIG"
    echo "Created $CONFIG from example.cfg: set your serial port and Moonraker host on the page."
fi
if [ ! -x "$VENV/bin/python" ] || [ "$REQUIREMENTS" -nt "$VENV/.installed" ]; then
    echo "Installing the companion's dependencies..."
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install --quiet --prefer-binary -r "$REQUIREMENTS"
    touch "$VENV/.installed"
fi

companion_version() {
    stat -c '%n %i %y' "$CONFIG" companion/*.py 2>/dev/null || true
}

# Runs the companion again after every change. A config it cannot use stops it: the page stays up meanwhile.
run_companion() {
    local CHILD="" VERSION
    trap 'kill "$CHILD" 2>/dev/null || true; wait "$CHILD" 2>/dev/null || true; exit 0' TERM
    while true; do
        VERSION="$(companion_version)"
        "$VENV/bin/python" companion/companion.py "$CONFIG" &
        CHILD=$!
        local RUNNING=true
        while [ "$(companion_version)" = "$VERSION" ]; do
            if $RUNNING && ! kill -0 "$CHILD" 2>/dev/null; then
                RUNNING=false
                echo "[dev] The companion stopped (see above). It starts again when $CONFIG changes."
            fi
            sleep 0.5
        done
        echo "[dev] Restarting the companion..."
        kill "$CHILD" 2>/dev/null || true
        wait "$CHILD" 2>/dev/null || true
    done
}

PIDS=()
cleanup() {
    trap - EXIT INT TERM
    if [ "${#PIDS[@]}" -gt 0 ]; then
        kill "${PIDS[@]}" 2>/dev/null || true
        wait "${PIDS[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 0' INT TERM

if command -v npm >/dev/null; then
    if [ ! -d web/node_modules ] || [ web/package-lock.json -nt web/node_modules ]; then
        echo "Installing the page's dependencies..."
        (cd web && npm ci --silent && touch node_modules)
    fi
    node web/build.mjs --watch &
    PIDS+=($!)
else
    echo "No npm: the page is served as built in web/dist."
fi

python3 scripts/web-dev.py --port "${HC_WEB_PORT:-8098}" --config "$CONFIG" &
PIDS+=($!)

run_companion &
PIDS+=($!)

# When the page's server or build stops (like a port in use), stop the rest too.
wait -n
