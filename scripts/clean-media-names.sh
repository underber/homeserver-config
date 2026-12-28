#!/usr/bin/env bash
set -euo pipefail

LIBRARY="${LIBRARY:-/srv/media/music/library}"
MODE="${1:---dry-run}"

case "$MODE" in
  --dry-run|--apply) ;;
  *) echo "usage: $0 [--dry-run|--apply]" >&2; exit 2 ;;
esac

clean_stem() {
  local name="$1"

  # Remove unambiguous downloader/video-site decoration while retaining the
  # artist and song title. Deliberately avoid guessing artist/title metadata.
  name="$(printf '%s' "$name" | sed -E \
    -e 's/[[:space:]]*\[[A-Za-z0-9_-]{11}\][[:space:]]*$//' \
    -e 's/^【(MV|MAD|AMV)】[[:space:]]*//' \
    -e 's/^[[:space:]]*\[(Official|OFFICIAL)\][[:space:]]*//' \
    -e 's/[[:space:]]*\((Official)[[:space:]]+(Music[[:space:]]+Video|Video|Audio)\)[[:space:]]*$//I' \
    -e 's/[[:space:]]*\[(Official)[[:space:]]+(Music[[:space:]]+Video|Video|Audio)\][[:space:]]*$//I' \
    -e 's/[[:space:]]*(Official)[[:space:]]+(Music[[:space:]]+Video|Video|Audio)[[:space:]]*$//I' \
    -e 's/[[:space:]]*[\(（]?(Music[[:space:]]+Video|MV)[\)）]?[[:space:]]*$//I' \
    -e 's/[[:space:]]+$//' \
    -e 's/^[[:space:]]+//')"

  printf '%s' "$name"
}

renamed=0
skipped=0

while IFS= read -r -d '' src; do
  file="${src##*/}"
  ext="${file##*.}"
  stem="${file%.*}"
  clean="$(clean_stem "$stem")"

  [ -n "$clean" ] || { echo "SKIP empty: $file"; skipped=$((skipped + 1)); continue; }
  [ "$clean" != "$stem" ] || continue

  dest="$LIBRARY/$clean.$ext"
  if [ -e "$dest" ]; then
    echo "SKIP collision: $file -> ${dest##*/}"
    skipped=$((skipped + 1))
    continue
  fi

  echo "RENAME: $file -> ${dest##*/}"
  if [ "$MODE" = "--apply" ]; then
    mv -- "$src" "$dest"
  fi
  renamed=$((renamed + 1))
done < <(find "$LIBRARY" -maxdepth 1 -type f -print0)

echo "renamed=$renamed skipped=$skipped mode=$MODE"
