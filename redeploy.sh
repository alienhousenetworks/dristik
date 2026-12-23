#!/usr/bin/env bash

# ==============================================================================
# Dristik AI — Production Deployment & Redeployment Script
# ==============================================================================
# Pulls latest changes, rebuilds containers, runs healthchecks, and launches.
# Usage:
#   ./redeploy.sh           # Pull git updates, rebuild & restart
#   ./redeploy.sh --no-pull # Rebuild & restart without pulling git
# ==============================================================================

set -e

BOLD='\033[1m'
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
DIM='\033[2m'
RESET='\033[0m'

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${ROOT_DIR}/.env"

echo -e "${CYAN}${BOLD}"
echo "  ██████╗ ██████╗ ██╗███████╗████████╗██╗██╗  ██╗    █████╗ ██╗"
echo "  ██╔══██╗██╔══██╗██║██╔════╝╚══██╔══╝██║██║ ██╔╝   ██╔══██╗██║"
echo "  ██║  ██║██████╔╝██║███████╗   ██║   ██║█████╔╝    ███████║██║"
echo "  ██║  ██║██╔══██╗██║╚════██║   ██║   ██║██╔═██╗    ██╔══██║██║"
echo "  ██████╔╝██║  ██║██║███████║   ██║   ██║██║  ██╗██╗██║  ██║██║"
echo "  ╚═════╝ ╚═╝  ╚═╝╚═╝╚══════╝   ╚═╝   ╚═╝╚═╝  ╚═╝╚═╝╚═╝  ╚═╝╚═╝"
echo -e "${RESET}"
echo -e "  ${BOLD}Automated Production Deployment${RESET}"
echo "  ----------------------------------------------------------------"
echo ""

# ------------------------------------------------------------------------------
# 1. Environment Verification
# ------------------------------------------------------------------------------
if [ ! -f "$ENV_FILE" ]; then
    echo -e "${RED}✗ Error: .env file not found at ${ENV_FILE}!${RESET}"
    echo -e "  Please run ${BOLD}./setup.sh${RESET} first to initialize your environment."
    exit 1
fi

# Read AUTH_SECRET from the file before sourcing. A failed source (unquoted
# values with spaces or parentheses) used to leave the shell variable empty
# and this script then replaced the live secret.
file_auth_secret="$(
python3 - "$ENV_FILE" <<'PY'
import pathlib, sys
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
value = ""
for line in text.splitlines():
    stripped = line.strip()
    if stripped.startswith("AUTH_SECRET="):
        value = stripped.split("=", 1)[1].strip().strip('"').strip("'")
        break
sys.stdout.write(value)
PY
)"

# Load variables from .env. Do not abort if one assignment cannot be sourced.
set -a
set +e
source "$ENV_FILE" 2>/dev/null
set -e
set +a

if [ -n "$file_auth_secret" ]; then
    export AUTH_SECRET="$file_auth_secret"
fi

# Validate AUTH_SECRET length or auto-generate. Never replace a secret that
# is already present and strong in the file.
if [ -z "$AUTH_SECRET" ] || [ ${#AUTH_SECRET} -lt 32 ] || [ "$AUTH_SECRET" = "dristik-dev-secret-change-me" ]; then
    echo -e "${YELLOW}⚡ Notice: AUTH_SECRET in .env is missing or weak. Auto-generating a secure 32-byte secret...${RESET}"
    NEW_SECRET=$(openssl rand -hex 32 2>/dev/null || python3 -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || date +%s%N | sha256sum | head -c 64)
    if grep -q "^AUTH_SECRET=" "$ENV_FILE" 2>/dev/null; then
        # Replace existing key in .env
        sed -i "s/^AUTH_SECRET=.*/AUTH_SECRET=${NEW_SECRET}/" "$ENV_FILE" 2>/dev/null || sed -i "" "s/^AUTH_SECRET=.*/AUTH_SECRET=${NEW_SECRET}/" "$ENV_FILE" 2>/dev/null || true
    else
        echo "AUTH_SECRET=${NEW_SECRET}" >> "$ENV_FILE"
    fi
    export AUTH_SECRET="$NEW_SECRET"
    echo -e "${GREEN}✓ Generated secure AUTH_SECRET and updated ${ENV_FILE}${RESET}"
fi

# Validate SYSTEM_ADMIN_PASSWORD
if [ -z "$SYSTEM_ADMIN_PASSWORD" ] || [ "$SYSTEM_ADMIN_PASSWORD" = "DristikAdmin1!" ]; then
    echo -e "${YELLOW}⚠ Warning: Using default or empty SYSTEM_ADMIN_PASSWORD in .env.${RESET}"
fi

# Check Docker
DOCKER_CMD="docker"
if ! command -v docker >/dev/null 2>&1; then
    echo -e "${RED}✗ Error: Docker is not installed. Run ./setup.sh to install it.${RESET}"
    exit 1
fi

if ! docker info >/dev/null 2>&1; then
    if sudo docker info >/dev/null 2>&1; then
        DOCKER_CMD="sudo docker"
    else
        echo -e "${RED}✗ Error: Docker daemon is not running.${RESET}"
        exit 1
    fi
fi

# Check Docker Compose command syntax
if $DOCKER_CMD compose version >/dev/null 2>&1; then
    COMPOSE_CMD="$DOCKER_CMD compose"
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD="docker-compose"
else
    echo -e "${RED}✗ Error: Neither 'docker compose' nor 'docker-compose' found.${RESET}"
    exit 1
fi

# ------------------------------------------------------------------------------
# 2. Git Synchronization (alienhousenetworks/dristik:main)
# ------------------------------------------------------------------------------
REPO_URL="https://github.com/alienhousenetworks/dristik.git"
REPO_BRANCH="main"

SKIP_PULL=false
for arg in "$@"; do
    if [ "$arg" = "--no-pull" ]; then
        SKIP_PULL=true
    fi
done

if [ "$SKIP_PULL" = false ]; then
    if [ -d "${ROOT_DIR}/.git" ]; then
        echo -e "${CYAN}▶ Verifying and syncing with repository (${BOLD}${REPO_URL}${RESET})...${RESET}"
        CURRENT_ORIGIN=$(git config --get remote.origin.url 2>/dev/null || true)
        
        # Ensure remote origin is configured and points to the official repository
        if [ -z "$CURRENT_ORIGIN" ]; then
            git remote add origin "$REPO_URL" 2>/dev/null || true
            echo -e "  ${GREEN}✓ Added remote origin: ${REPO_URL}${RESET}"
        elif [ "$CURRENT_ORIGIN" != "$REPO_URL" ] && [ "$CURRENT_ORIGIN" != "git@github.com:alienhousenetworks/dristik.git" ]; then
            echo -e "  ${YELLOW}⚡ Updating git remote origin: ${CURRENT_ORIGIN} -> ${REPO_URL}${RESET}"
            git remote set-url origin "$REPO_URL" 2>/dev/null || true
        fi

        # Fetch and sync latest code from main branch
        git fetch origin "$REPO_BRANCH" 2>/dev/null || true
        CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "$REPO_BRANCH")
        if [ "$CURRENT_BRANCH" != "$REPO_BRANCH" ]; then
            git checkout "$REPO_BRANCH" 2>/dev/null || true
        fi

        if git pull --ff-only origin "$REPO_BRANCH" 2>/dev/null; then
            echo -e "  ${GREEN}✓ Successfully synced latest changes from ${REPO_BRANCH}.${RESET}"
        elif git pull origin "$REPO_BRANCH" 2>/dev/null; then
            echo -e "  ${GREEN}✓ Merged latest updates from ${REPO_BRANCH}.${RESET}"
        else
            echo -e "  ${YELLOW}⚠ Git pull skipped or encountered local workspace changes; proceeding with local code.${RESET}"
        fi

        LATEST_COMMIT=$(git log -1 --format="%h — %s (%ci)" 2>/dev/null || echo "HEAD")
        echo -e "  ${GREEN}✓ Deploying revision: ${BOLD}${LATEST_COMMIT}${RESET}"
        echo ""
    else
        echo -e "  ${DIM}ℹ Standalone directory detected (no .git repository). Skipping git sync.${RESET}"
        echo ""
    fi
fi

# ------------------------------------------------------------------------------
# 3. Docker Compose Build & Launch
# ------------------------------------------------------------------------------
echo -e "${CYAN}▶ Building and starting containers in background...${RESET}"
cd "${ROOT_DIR}"

# Ensure backend/.env is synchronized with root .env
cp "${ENV_FILE}" "${ROOT_DIR}/backend/.env" 2>/dev/null || true

# Enable Docker BuildKit for parallel, cached, high-speed builds
export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1

# Build first, while the current containers keep serving: a failed build stops here (set -e) and leaves the site up
$COMPOSE_CMD build

# Replace the containers
$COMPOSE_CMD up -d --force-recreate --remove-orphans

echo -e "  ${GREEN}✓ Containers built and started.${RESET}"
echo ""

# ------------------------------------------------------------------------------
# 4. Healthcheck
# ------------------------------------------------------------------------------
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

echo -e "${CYAN}▶ Waiting for backend healthcheck (http://localhost:${BACKEND_PORT}/health)...${RESET}"

RETRIES=40
HEALTHY=false
while [ $RETRIES -gt 0 ]; do
    if curl -s -f "http://localhost:${BACKEND_PORT}/health" >/dev/null 2>&1; then
        HEALTHY=true
        break
    fi
    printf "."
    sleep 2
    RETRIES=$((RETRIES - 1))
done
echo ""

if [ "$HEALTHY" = true ]; then
    echo -e "  ${GREEN}✓ Backend is healthy and ready!${RESET}"
else
    echo -e "  ${YELLOW}⚠ Healthcheck did not respond within timeout.${RESET}"
    echo -e "    Check container logs using: ${BOLD}${COMPOSE_CMD} logs api${RESET}"
fi

# ------------------------------------------------------------------------------
# 5. Public IP Detection & Deployment Summary
# ------------------------------------------------------------------------------
PUBLIC_IP=$(curl -s --max-time 3 https://api.ipify.org 2>/dev/null || curl -s --max-time 3 https://ifconfig.me 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || echo "YOUR_SERVER_IP")

echo ""
echo "================================================================"
echo -e "${GREEN}${BOLD}🚀 Dristik AI is Live & Operational!${RESET}"
echo "================================================================"
echo ""
echo -e "  ${BOLD}🌐 Web Dashboard:${RESET}    ${CYAN}http://${PUBLIC_IP}:${FRONTEND_PORT}${RESET}"
echo -e "  ${BOLD}🔌 Backend API:${RESET}      ${CYAN}http://${PUBLIC_IP}:${BACKEND_PORT}${RESET}"
echo -e "  ${BOLD}📚 API Documentation:${RESET} ${CYAN}http://${PUBLIC_IP}:${BACKEND_PORT}/docs${RESET}"
echo ""
echo -e "  ${BOLD}🔐 Admin Login:${RESET}"
echo -e "     Email:    ${BOLD}${SYSTEM_ADMIN_EMAIL:-admin@dristik.ai}${RESET}"
echo -e "     Password: ${BOLD}${SYSTEM_ADMIN_PASSWORD}${RESET}"
echo ""
echo -e "  ${BOLD}📋 Useful Operations:${RESET}"
echo -e "     • View live logs:     ${CYAN}${COMPOSE_CMD} logs -f${RESET}"
echo -e "     • Check container:    ${CYAN}${COMPOSE_CMD} ps${RESET}"
echo -e "     • Re-deploy updates:  ${CYAN}./redeploy.sh${RESET}"
echo -e "     • Stop services:      ${CYAN}${COMPOSE_CMD} down${RESET}"
echo "================================================================"
echo ""
