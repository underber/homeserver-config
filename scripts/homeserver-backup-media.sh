#!/usr/bin/env bash
# Weekly backup of media library and VirtualBox VMs into the same restic
# repository as the daily backup. Note: the repository lives on the same
# USB HDD as the media, so this protects against deletion/corruption and
# SSD failure (VMs), but not against failure of that USB HDD itself.
set -euo pipefail

umask 077
ENV_FILE="${BACKUP_ENV_FILE:-/etc/homeserver-backup.env}"
CACHE="${BACKUP_CACHE:-/srv/backup/cache}"

[[ -r "$ENV_FILE" ]] || { echo "Missing $ENV_FILE" >&2; exit 1; }
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
: "${RESTIC_REPOSITORY:?Set RESTIC_REPOSITORY in $ENV_FILE}"

# Capacity guard (added 2026-12-28): abort before backup if the repository
# has grown far beyond its normal size (~167GB) or free space is low.
# This prevents a repeat of the 2026-12-26 recursive-backup blowup.
REPO_MAX_GB="${REPO_MAX_GB:-250}"
FREE_MIN_GB="${FREE_MIN_GB:-50}"
repo_gb=$(du -sBG "$RESTIC_REPOSITORY" 2>/dev/null | cut -f1 | tr -dc '0-9')
free_gb=$(df -BG --output=avail "$RESTIC_REPOSITORY" | tail -1 | tr -dc '0-9')
if (( ${repo_gb:-0} > REPO_MAX_GB || ${free_gb:-999} < FREE_MIN_GB )); then
    msg="バックアップを中止しました: リポジトリ ${repo_gb}GB (上限 ${REPO_MAX_GB}GB) / 空き ${free_gb}GB (下限 ${FREE_MIN_GB}GB)"
    echo "$msg" >&2
    topic=$(grep -oP 'NTFY_TOPIC=\K[^" ]+' /etc/homeserver-healthcheck.env 2>/dev/null || true)
    [[ -n "$topic" ]] && curl -s -m 15 -H "Title: Backup guard" -d "$msg" "http://127.0.0.1:8089/$topic" >/dev/null || true
    exit 1
fi
echo "capacity guard ok: repo ${repo_gb}GB, free ${free_gb}GB"

: "${RESTIC_PASSWORD_FILE:?Set RESTIC_PASSWORD_FILE in $ENV_FILE}"

install -d -m 0700 "$CACHE"
export XDG_CACHE_HOME="$CACHE"

# NOTE: /srv/media is the root of the USB HDD filesystem and contains
# homeserver-restic itself; it must be excluded or restic backs up its
# own repository recursively.
restic backup --retry-lock 30m --tag media-vm \
    /srv/media "/home/volkh/VirtualBox VMs" \
    --exclude='/srv/media/homeserver-restic' \
    --exclude='/srv/media/lost+found' \
    --exclude='**/cache/**' \
    --exclude='**/*.log'

restic forget --retry-lock 30m --tag media-vm \
    --keep-weekly 4 --keep-monthly 6 --prune
