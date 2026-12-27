#!/usr/bin/env bash
# Pulls live config files from their canonical locations into this repo.
# Run before "git add" to capture current state.

set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"

ok()   { echo "  [ok] $*"; }
skip() { echo "  [--] $*"; }
warn() { echo "  [!!] $*" >&2; }

sync_file() {
    local src="$1" dst="$2"
    if [[ -f "$src" ]]; then
        mkdir -p "$(dirname "$dst")"
        cp "$src" "$dst"
        ok "$src"
    else
        skip "$src (not found)"
    fi
}

sync_dir() {
    local src="$1" dst="$2"
    shift 2
    local extra_excludes=("$@")

    if [[ ! -d "$src" ]]; then
        skip "$src/ (not found)"
        return
    fi

    mkdir -p "$dst"
    rsync -a --delete \
        --exclude='.env' \
        --exclude='*.env' \
        --exclude='secrets/' \
        --exclude='*.secret' \
        --exclude='*.key' \
        --exclude='*.pem' \
        --exclude='data/' \
        --exclude='db/' \
        --exclude='media/' \
        --exclude='downloads/' \
        --exclude='cache/' \
        --exclude='.backup-*/' \
        --exclude='__pycache__/' \
        --exclude='*.wants/' \
        "${extra_excludes[@]+"${extra_excludes[@]}"}" \
        "$src/" "$dst/"
    ok "$src/"
}

echo "==> Syncing docker compose files  (/srv/docker/ -> docker/)"
for svc in /srv/docker/*/; do
    name="$(basename "$svc")"
    for f in docker-compose.yml compose.yml; do
        if [[ -f "$svc$f" ]]; then
            dst="$REPO/docker/$name/$f"
            mkdir -p "$(dirname "$dst")"
            cp "$svc$f" "$dst"
            ok "$svc$f"
            break
        fi
    done
    # Also capture build/config files that live alongside the compose file
    for f in Dockerfile .dockerignore Caddyfile requirements.txt; do
        if [[ -f "$svc$f" ]]; then
            dst="$REPO/docker/$name/$f"
            mkdir -p "$(dirname "$dst")"
            cp "$svc$f" "$dst"
            ok "$svc$f"
        fi
    done
done

echo "==> Syncing Caddyfile  (/etc/caddy/Caddyfile -> caddy/)"
sync_file /etc/caddy/Caddyfile "$REPO/caddy/Caddyfile"

echo "==> Syncing systemd user units  (~/.config/systemd/user/ -> systemd/user/)"
sync_dir ~/.config/systemd/user "$REPO/systemd/user"

echo "==> Syncing selected systemd system units"
if [[ -d /etc/systemd/system ]]; then
    mkdir -p "$REPO/systemd/system"
    units=(AdGuardHome.service manga-by-date.service manga-zip2cbz.service
           media-sort.service music-classify.service media-library-watch.service
           media-library-refresh.service start-api.service
           wav2flac.service homeserver-backup.service homeserver-backup.timer
           chatgpt-archive.service chatgpt-archive.timer
           homeserver-healthcheck.service homeserver-healthcheck.timer
           duckdns-update.service duckdns-update.timer
           kakeibo-firefly-import.service kakeibo-firefly-import.timer
           homeserver-backup-media.service homeserver-backup-media.timer
           healthchecks-ping.service healthchecks-ping.timer
           smart-check.service smart-check.timer
           wifi-watchdog.service wifi-watchdog.timer
           bank-csv-import.service bank-csv-import.path)
    for unit in "${units[@]}"; do
        sync_file "/etc/systemd/system/$unit" "$REPO/systemd/system/$unit"
    done
    # Drop-in overrides (e.g. RestartSec, caddy-tailscale ExecStart)
    for unit in "${units[@]}" caddy.service; do
        if [[ -d "/etc/systemd/system/$unit.d" ]]; then
            mkdir -p "$REPO/systemd/system/$unit.d"
            rsync -a --delete "/etc/systemd/system/$unit.d/" "$REPO/systemd/system/$unit.d/"
            ok "/etc/systemd/system/$unit.d/"
        fi
    done
else
    skip "/etc/systemd/system/ (not found)"
fi

echo "==> Syncing web/start  (/srv/www/start/ -> web/start/)"
sync_dir /srv/www/start "$REPO/web/start"

echo "==> Syncing scripts  (/srv/scripts/ -> scripts/)"
sync_dir /srv/scripts "$REPO/scripts"

echo ""
echo "Done. Review with: git -C '$REPO' diff"
