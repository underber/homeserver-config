#!/usr/bin/env bash
# Rebuild /srv/media/manga/by-date/ with cbz symlinks numbered by mtime
# (the original archive's creation date — what the user calls "作成日").
# Newest gets 0001.

set -euo pipefail

LIBRARY="/srv/media/manga/library"
DEST="/srv/media/manga/by-date"

mkdir -p "$DEST"
find "$DEST" -mindepth 1 -delete

find "$LIBRARY" -type f -name '*.cbz' -printf '%T@\t%p\n' |
    sort -k1,1nr |
    awk -F'\t' '{print NR"\t"$2}' |
    while IFS=$'\t' read -r idx f; do
        base=$(basename "$f")
        base_noext="${base%.cbz}"
        series=$(basename "$(dirname "$f")")
        if [[ "$base_noext" == "$series" ]]; then
            name=$(printf '%04d_%s' "$idx" "$base")
        else
            name=$(printf '%04d_%s - %s' "$idx" "$series" "$base")
        fi
        ln -s "$f" "$DEST/$name" || echo "WARN: failed to link: $name" >&2
    done

count=$(find "$DEST" -mindepth 1 -maxdepth 1 -type l | wc -l)
echo "Created $count symlinks in $DEST"

# Sync each series-folder mtime to the newest cbz mtime inside it,
# so a "modified date" sort lists folders in archive-creation-date order.
find "$LIBRARY" -mindepth 1 -maxdepth 1 -type d -print0 |
    while IFS= read -r -d '' dir; do
        newest=$(find "$dir" -type f -name '*.cbz' -printf '%T@\n' |
                 sort -nr | head -1)
        if [[ -n "$newest" ]]; then
            touch -d "@${newest%.*}" "$dir" || echo "WARN: cannot set mtime on $dir" >&2
        fi
    done

# Tell Nextcloud to refresh its DB so the new mtimes/symlinks are visible.
docker exec -u www-data nextcloud-app-1 \
    php occ files:scan --path='volkh/files/media/manga' --quiet \
    >/dev/null || echo "WARN: occ files:scan failed" >&2

# files:scan only updates storage_mtime, but the Web UI sorts by mtime.
# Force them in sync for the manga library.
storage_id=$(docker exec nextcloud-db-1 psql -U nextcloud -d nextcloud -t -A -c \
    "SELECT numeric_id FROM oc_storages WHERE id = 'local::/mnt/media/';" 2>/dev/null || true)
if [[ "$storage_id" =~ ^[0-9]+$ ]]; then
    docker exec nextcloud-db-1 psql -U nextcloud -d nextcloud -v ON_ERROR_STOP=1 -c \
        "UPDATE oc_filecache SET mtime = storage_mtime WHERE storage = $storage_id AND path LIKE 'manga/library/%' AND mtime != storage_mtime;" \
        >/dev/null || echo "WARN: mtime sync UPDATE failed" >&2
else
    echo "WARN: could not resolve Nextcloud storage id for /mnt/media" >&2
fi
