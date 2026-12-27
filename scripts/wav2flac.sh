#!/usr/bin/env bash
set -euo pipefail

WATCH="${WATCH:-/srv/incoming/music}"
DEST="${DEST:-/srv/media/music/classify}"
DOUJIN="${DOUJIN:-/srv/media/music/doujin}"

mkdir -p "$WATCH" "$DEST" "$DOUJIN"

wait_until_stable() {
    local file="$1"
    local old_size=-1
    local new_size=0

    while [ -f "$file" ]; do
        new_size=$(stat -c%s "$file" 2>/dev/null || echo 0)
        if [ "$new_size" -eq "$old_size" ] && [ "$new_size" -gt 0 ]; then
            return 0
        fi
        old_size="$new_size"
        sleep 1
    done
    return 1
}

process_all() {
    local changed=0

    find "$WATCH" -type f -print0 | while IFS= read -r -d '' FILE
    do
        REL_PATH="${FILE#$WATCH/}"
        REL_DIR="$(dirname "$REL_PATH")"
        if [ "$REL_DIR" = "." ]; then
            OUT_DIR="$DEST"
        else
            OUT_DIR="$DOUJIN/$REL_DIR"
        fi
        mkdir -p "$OUT_DIR"

        BASENAME="$(basename "$FILE")"
        NAME="${BASENAME%.*}"
        EXT="${FILE##*.}"
        EXT_LOWER="$(printf '%s' "$EXT" | tr '[:upper:]' '[:lower:]')"

        case "$EXT_LOWER" in
            wav)
                OUT_FILE="$OUT_DIR/$NAME.flac"
                if [ -f "$OUT_FILE" ]; then
                    echo "skip duplicate (dest exists): $REL_PATH"
                elif [ -f "$FILE" ]; then
                    wait_until_stable "$FILE"
                    if [ -f "$FILE" ]; then
                        ffmpeg -nostdin -i "$FILE" -vn -map_metadata -1 -c:a flac -compression_level 8 "$OUT_FILE" -y 2>/dev/null && rm -f "$FILE"
                        changed=1
                    fi
                fi
                ;;
            mp3|flac|m4a|aac|ogg|opus)
                OUT_FILE="$OUT_DIR/$BASENAME"
                if [ -f "$OUT_FILE" ]; then
                    echo "skip duplicate (dest exists): $REL_PATH"
                elif [ -f "$FILE" ]; then
                    wait_until_stable "$FILE"
                    if [ -f "$FILE" ]; then
                        mv -n -- "$FILE" "$OUT_FILE"
                        changed=1
                    fi
                fi
                ;;
            jpg|jpeg|png|webp|gif|bmp|mp4|m4v|mov)
                OUT_FILE="$OUT_DIR/$BASENAME"
                if [ -f "$OUT_FILE" ]; then
                    echo "skip duplicate (dest exists): $REL_PATH"
                elif [ -f "$FILE" ]; then
                    wait_until_stable "$FILE"
                    if [ -f "$FILE" ]; then
                        mv -n -- "$FILE" "$OUT_FILE"
                        changed=1
                    fi
                fi
                ;;
        esac
    done

    find "$WATCH" -mindepth 1 -type d -empty -delete

    return 0
}

main_cycle() {
    process_all
}

# 起動時に一度全部処理
main_cycle

[[ "${WAV2FLAC_ONESHOT:-0}" == 1 ]] && exit 0

# 完成したファイルだけ監視
inotifywait -m -r -e moved_to -e close_write "$WATCH" | while read -r path action file
do
    sleep 1
    main_cycle
done
