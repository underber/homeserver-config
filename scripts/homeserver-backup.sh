#!/usr/bin/env bash
set -euo pipefail

umask 077
ENV_FILE="${BACKUP_ENV_FILE:-/etc/homeserver-backup.env}"
STAGE="${BACKUP_STAGE:-/srv/backup/staging}"
CACHE="${BACKUP_CACHE:-/srv/backup/cache}"

[[ -r "$ENV_FILE" ]] || { echo "Missing $ENV_FILE" >&2; exit 1; }
# Export sourced values so restic and docker subprocesses receive them.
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

install -d -m 0700 "$STAGE" "$CACHE"
export XDG_CACHE_HOME="$CACHE"
maintenance=0
cleanup() {
    if (( maintenance )); then
        docker exec -u www-data nextcloud-app-1 php occ maintenance:mode --off >/dev/null || true
    fi
    find "$STAGE" -mindepth 1 -delete
}
trap cleanup EXIT

# Keep Nextcloud files and its database mutually consistent while restic reads them.
docker exec -u www-data nextcloud-app-1 php occ maintenance:mode --on
maintenance=1
docker exec nextcloud-db-1 pg_dumpall -U "${POSTGRES_USER:-nextcloud}" \
    | gzip -c >"$STAGE/nextcloud-postgres.sql.gz"
mkdir -p "$STAGE/portainer-data"
docker cp portainer:/data/. "$STAGE/portainer-data/"

restic backup \
    /srv/docker /srv/scripts /etc/caddy /etc/systemd/system \
    /var/lib/docker/volumes/nextcloud_nextcloud_data/_data \
    /var/lib/docker/volumes/omniroute-data/_data "$STAGE" \
    --one-file-system \
    --exclude='**/cache/**' \
    --exclude='**/*.log'

docker exec -u www-data nextcloud-app-1 php occ maintenance:mode --off
maintenance=0

restic forget --keep-daily 7 --keep-weekly 5 --keep-monthly 12 --prune
restic check --read-data-subset=5%
