#!/usr/bin/env bash

set -Eeuo pipefail

# ==========================================
# Configuration
# ==========================================

BACKEND_HOST="127.0.0.1"
BACKEND_PORT=8000

FRONTEND_HOST="127.0.0.1"
FRONTEND_PORT=5000

APP_IMPORT="app.main:app"
HTML_FILE="index.html"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMP_DIR=""

BACKEND_PID=""
FRONTEND_PID=""
BACKEND_TUNNEL_PID=""
FRONTEND_TUNNEL_PID=""

BACKEND_STARTED=false

# ==========================================
# Cleanup
# ==========================================

cleanup() {
    echo
    echo "Stopping deployment processes..."

    for pid in \
        "$FRONTEND_TUNNEL_PID" \
        "$BACKEND_TUNNEL_PID" \
        "$FRONTEND_PID"
    do
        if [[ -n "$pid" ]]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done

    if [[ "$BACKEND_STARTED" == true && -n "$BACKEND_PID" ]]; then
        kill "$BACKEND_PID" 2>/dev/null || true
        wait "$BACKEND_PID" 2>/dev/null || true
    fi

    if [[ -n "$TEMP_DIR" ]]; then
        rm -rf "$TEMP_DIR"
    fi

    echo "Stopped."
}

trap cleanup EXIT INT TERM

# ==========================================
# Cloudflare Tunnel Manager
# ==========================================

TUNNEL_PID=""
TUNNEL_URL=""

create_quick_tunnel() {
    local name="$1"
    local port="$2"
    local logfile="$3"
    local health_path="$4"

    local max_attempts=3
    local max_wait=40
    local dns_wait=60

    TUNNEL_PID=""
    TUNNEL_URL=""

    for attempt in $(seq 1 "$max_attempts"); do

        echo
        echo "$name tunnel: Attempt $attempt/$max_attempts..."

        : > "$logfile"

        cloudflared tunnel \
            --no-autoupdate \
            --url "http://127.0.0.1:$port" \
            > "$logfile" 2>&1 &

        TUNNEL_PID=$!

        # Wait for Cloudflare to generate a URL.

        for ((i=1; i<=max_wait; i++)); do

            TUNNEL_URL=$(
                grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' \
                    "$logfile" 2>/dev/null |
                    head -n 1 || true
            )

            if [[ -n "$TUNNEL_URL" ]] &&
                kill -0 "$TUNNEL_PID" 2>/dev/null; then
                break
            fi

            if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
                break
            fi

            sleep 1
        done

        if [[ -z "$TUNNEL_URL" ]] ||
            ! kill -0 "$TUNNEL_PID" 2>/dev/null; then

            echo "WARNING: Could not generate $name tunnel URL."

        else

            echo "$name URL generated: $TUNNEL_URL"
            echo "Checking public DNS and HTTPS availability..."

            local hostname="${TUNNEL_URL#https://}"
            local READY=false

            # Wait for public DNS and HTTPS to become available.

            for ((i=1; i<=dns_wait; i++)); do

                if dig +short @1.1.1.1 "$hostname" A 2>/dev/null |
                    grep -qE '^[0-9]+\.' &&
                    getent ahostsv4 "$hostname" >/dev/null 2>&1; then

                    if curl -fsS \
                        --connect-timeout 5 \
                        --max-time 10 \
                        "$TUNNEL_URL$health_path" \
                        >/dev/null 2>&1; then

                        READY=true
                        break
                    fi
                fi

                if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
                    break
                fi

                sleep 1
            done

            if [[ "$READY" == true ]]; then
                echo "$name tunnel is publicly accessible."
                return 0
            fi

            echo "WARNING: $name tunnel failed public readiness checks."
        fi

        # Discard unsuccessful tunnel.

        echo "Discarding unsuccessful $name tunnel..."

        kill "$TUNNEL_PID" 2>/dev/null || true
        wait "$TUNNEL_PID" 2>/dev/null || true

        TUNNEL_PID=""
        TUNNEL_URL=""

        if [[ "$attempt" -lt "$max_attempts" ]]; then
            echo "Retrying in 3 seconds..."
            sleep 3
        fi

    done

    echo "ERROR: $name tunnel failed after $max_attempts attempts."

    return 1
}

# ==========================================
# Requirements
# ==========================================

echo "[1/6] Checking requirements..."

for cmd in cloudflared python3 curl dig getent; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "ERROR: $cmd is not installed."
        exit 1
    fi
done

if [[ ! -f "$PROJECT_DIR/$HTML_FILE" ]]; then
    echo "ERROR: $HTML_FILE not found."
    exit 1
fi

if ! command -v uvicorn >/dev/null 2>&1; then
    if [[ -x "$PROJECT_DIR/venv/bin/uvicorn" ]]; then
        export PATH="$PROJECT_DIR/venv/bin:$PATH"
    else
        echo "ERROR: Uvicorn not found. Activate your virtual environment."
        exit 1
    fi
fi

# ==========================================
# Start Backend
# ==========================================

echo
echo "[2/6] Checking FastAPI backend..."

if curl -fsS "http://127.0.0.1:$BACKEND_PORT/openapi.json" >/dev/null 2>&1; then

    echo "An API is already responding on port $BACKEND_PORT; reusing it."

else

    echo "Starting FastAPI: $APP_IMPORT"

    cd "$PROJECT_DIR"

    uvicorn "$APP_IMPORT" \
        --host 0.0.0.0 \
        --port "$BACKEND_PORT" \
        > "$PROJECT_DIR/uvicorn-deploy.log" 2>&1 &

    BACKEND_PID=$!
    BACKEND_STARTED=true

    READY=false

    for i in {1..30}; do

        if curl -fsS \
            "http://127.0.0.1:$BACKEND_PORT/openapi.json" \
            >/dev/null 2>&1; then

            READY=true
            break
        fi

        if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
            echo "ERROR: FastAPI failed to start."
            cat "$PROJECT_DIR/uvicorn-deploy.log"
            exit 1
        fi

        sleep 1
    done

    if [[ "$READY" != true ]]; then
        echo "ERROR: FastAPI did not become ready."
        cat "$PROJECT_DIR/uvicorn-deploy.log"
        exit 1
    fi

    echo "FastAPI is running."
fi

# ==========================================
# Create Backend Tunnel
# ==========================================

echo
echo "[3/6] Creating backend Cloudflare tunnel..."

if create_quick_tunnel \
    "Backend" \
    "$BACKEND_PORT" \
    "$PROJECT_DIR/cloudflared-backend.log" \
    "/openapi.json"; then

    BACKEND_TUNNEL_PID=$TUNNEL_PID
    BACKEND_URL=$TUNNEL_URL

else

    echo "ERROR: Backend tunnel creation failed."
    exit 1
fi

echo
echo "Backend URL: $BACKEND_URL"

# ==========================================
# Prepare Frontend
# ==========================================

echo
echo "[4/6] Preparing frontend with the backend URL..."

TEMP_DIR=$(mktemp -d)

cp "$PROJECT_DIR/$HTML_FILE" "$TEMP_DIR/index.html"

python3 - "$TEMP_DIR/index.html" "$BACKEND_URL" <<'PYTHON'
import re
import sys

html_file = sys.argv[1]
backend_url = sys.argv[2]

with open(html_file, "r", encoding="utf-8") as f:
    html = f.read()

pattern = r'(<input\b(?=[^>]*\bid=["\']base["\'])(?=[^>]*\bvalue=["\'])[^>]*\bvalue=["\'])[^"\']*(["\'][^>]*>)'

updated, count = re.subn(
    pattern,
    lambda m: m.group(1) + backend_url + m.group(2),
    html,
    count=1
)

if count != 1:
    print("ERROR: Could not find the API URL input with id='base'.")
    sys.exit(1)

with open(html_file, "w", encoding="utf-8") as f:
    f.write(updated)

print("Frontend connected to backend successfully.")
print("Backend:", backend_url)
PYTHON

# ==========================================
# Start Frontend Server
# ==========================================

echo
echo "[5/6] Starting frontend server..."

python3 -m http.server "$FRONTEND_PORT" \
    --bind "$FRONTEND_HOST" \
    --directory "$TEMP_DIR" \
    > "$PROJECT_DIR/frontend-deploy.log" 2>&1 &

FRONTEND_PID=$!

FRONTEND_READY=false

for i in {1..15}; do

    if curl -fsS \
        "http://127.0.0.1:$FRONTEND_PORT/" \
        >/dev/null 2>&1; then

        FRONTEND_READY=true
        break
    fi

    if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
        echo "ERROR: Frontend server failed."
        cat "$PROJECT_DIR/frontend-deploy.log"
        exit 1
    fi

    sleep 1
done

if [[ "$FRONTEND_READY" != true ]]; then
    echo "ERROR: Frontend server did not become ready."
    exit 1
fi

# ==========================================
# Create Frontend Tunnel
# ==========================================

echo
echo "[6/6] Creating frontend Cloudflare tunnel..."

if create_quick_tunnel \
    "Frontend" \
    "$FRONTEND_PORT" \
    "$PROJECT_DIR/cloudflared-frontend.log" \
    "/"; then

    FRONTEND_TUNNEL_PID=$TUNNEL_PID
    FRONTEND_URL=$TUNNEL_URL

else

    echo "ERROR: Frontend tunnel creation failed."
    exit 1
fi

# ==========================================
# Deployment Complete
# ==========================================

echo
echo "============================================"
echo "          DEPLOYMENT SUCCESSFUL"
echo "============================================"
echo
echo "Backend API:"
echo "$BACKEND_URL"
echo
echo "Frontend (SHARE THIS URL):"
echo "$FRONTEND_URL"
echo
echo "API Documentation:"
echo "$BACKEND_URL/docs"
echo
echo "============================================"
echo "Both tunnels passed public DNS and HTTPS checks."
echo "Press Ctrl+C to stop the deployment."
echo "============================================"

# ==========================================
# Keep Deployment Alive
# ==========================================

wait
