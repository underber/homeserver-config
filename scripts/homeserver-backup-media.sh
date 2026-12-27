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
