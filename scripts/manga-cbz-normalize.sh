#!/usr/bin/env bash
set -euo pipefail
BACKUP_ROOT="${MANGA_NORMALIZE_BACKUP_DIR:-/srv/media/manga/.normalize-backups}"
MAX_FILES="${MANGA_NORMALIZE_MAX_FILES:-5000}"
MAX_BYTES="${MANGA_NORMALIZE_MAX_BYTES:-2147483648}"
TEXT_SERIES_REGEX="${MANGA_TEXT_SERIES_REGEX:-^(幽霊少女)$}"
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
entry() { unzip -Z1 "$1" 2>/dev/null | awk 'tolower($0) ~ /comicinfo\.xml$/ { found=$0 } END { if (found != "") print found }'; }
chapter_no() { basename "$1" .cbz | perl -ne 'if (/(?:^|[ _.-])c(?:h(?:apter)?)?[ ._-]*([0-9]+(?:\.[0-9]+)?)/i) { print 0 + $1 }'; }
is_text_series() { basename "$(dirname "$1")" | grep -Eq "$TEXT_SERIES_REGEX"; }
is_text_chapter() { printf '%s' "$1" | grep -Eq '前編|後編|前篇|後篇|上編|中編|下編|上篇|中篇|下篇|(^|[ _―—:：-])続($|[ _―—:：-])'; }
series_has_numbered_sibling() { local archive="$1" sibling; while IFS= read -r -d "" sibling; do [ "$sibling" = "$archive" ] && continue; [ -n "$(chapter_no "$sibling")" ] && return 0; done < <(find "$(dirname "$archive")" -maxdepth 1 -type f -iname "*.cbz" -print0); return 1; }
text_title() { basename "$1" .cbz | perl -CSDA -pe 's/^.*?(?:^|[ _.-])c(?:h(?:apter)?)?[ ._-]*\d+(?:\.\d+)?[ _.-]*//i; s/^[\s　_―—:：-]+//; s/[\s　]+$//'; }
xml_get() { TAG="$1" perl -0777 -ne '$t=$ENV{TAG}; print $1 if m{<$t>(.*?)</$t>}s' "$2"; }
xml_set() { TAG="$2" VALUE="$3" perl -0pi -e '$t=$ENV{TAG}; $v=$ENV{VALUE}; if (s{<$t>.*?</$t>}{<$t>$v</$t>}s) { next } s{</ComicInfo>}{<$t>$v</$t>\n</ComicInfo>} or die "missing ComicInfo root\n"' "$1"; }
xml_remove() { TAG="$2" perl -0pi -e '$t=$ENV{TAG}; s{\s*<$t>.*?</$t>}{}gs' "$1"; }
extract_checked() {
  local archive="$1" dir="$2" overlap="${3:-0}" status=0 count bytes
  unzip -q "$archive" -d "$dir" || status=$?
  if [ "$status" -ne 0 ] && { [ "$overlap" -ne 1 ] || [ "$status" -ne 12 ]; }; then return "$status"; fi
  count="$(find "$dir" -type f | wc -l)"; bytes="$(du -sb "$dir" | awk '{print $1}')"
  [ "$count" -gt 0 ] && [ "$count" -le "$MAX_FILES" ] && [ "$bytes" -le "$MAX_BYTES" ]
}
backup() {
  local archive="$1" reason="$2" dir
  dir="$BACKUP_ROOT/$(date +%F)/$reason"
  mkdir -p "$dir"; cp -a "$archive" "$dir/$(basename "$archive")"; printf '%s' "$dir/$(basename "$archive")"
}
rebuild() {
  local archive="$1" dir="$2" new="${1}.normalize-new"
  (cd "$dir" && zip -q -r "$new" .); unzip -tq "$new" >/dev/null
  chmod --reference="$archive" "$new"; chgrp --reference="$archive" "$new" 2>/dev/null || true; mv "$new" "$archive"
}
normalize() {
  local archive="$1" ci work xml number title series desired saved
  [ -f "$archive" ] || die "not found: $archive"
  unzip -tq "$archive" >/dev/null || die "invalid CBZ; review then use --repair: $archive"
  ci="$(entry "$archive")"; [ -n "$ci" ] || { printf 'UNCHANGED no ComicInfo: %s\n' "$archive"; return; }
  work="$(mktemp -d)"; extract_checked "$archive" "$work"; xml="$work/$ci"
  number="$(chapter_no "$archive")"; title="$(xml_get Title "$xml")"; series="$(xml_get Series "$xml")"
  if [ -n "$number" ]; then
    xml_set "$xml" Number "$number"
    if is_text_chapter "$(basename "$archive" .cbz)"; then desired="$(text_title "$archive")"; [ -n "$desired" ] || desired="$title"; xml_set "$xml" Title "$desired"; else xml_set "$xml" Title ""; fi
  elif series_has_numbered_sibling "$archive"; then
    xml_set "$xml" Number 1
    if ! is_text_series "$archive"; then xml_set "$xml" Title ""; fi
  elif is_text_series "$archive"; then
    : # Explicit text-title series: preserve Title and Number.
  else
    xml_remove "$xml" Number; [ -n "$title" ] || { [ -z "$series" ] || xml_set "$xml" Title "$series"; }
  fi
  if cmp -s <(unzip -p "$archive" "$ci") "$xml"; then rm -rf "$work"; printf 'UNCHANGED normalized: %s\n' "$archive"; return; fi
  saved="$(backup "$archive" normalize)"; rebuild "$archive" "$work"; rm -rf "$work"; printf 'NORMALIZED %s (backup: %s)\n' "$archive" "$saved"
}
repair() {
  local archive="$1" work saved count
  [ -f "$archive" ] || die "not found: $archive"
  unzip -tq "$archive" >/dev/null 2>&1 && { printf 'UNCHANGED healthy: %s\n' "$archive"; return; }
  work="$(mktemp -d)"; extract_checked "$archive" "$work" 1 || die "cannot repair safely: $archive"
  count="$(find "$work" -type f | wc -l)"; saved="$(backup "$archive" repair)"; rebuild "$archive" "$work"; rm -rf "$work"
  printf 'REPAIRED %s (%s files; backup: %s)\n' "$archive" "$count" "$saved"
}
audit() {
  local root="$1" archive ci title meta file failures=0 checked=0
  while IFS= read -r -d '' archive; do
    checked=$((checked+1)); unzip -tq "$archive" >/dev/null 2>&1 || { printf 'INVALID_ARCHIVE\t%s\n' "$archive"; failures=$((failures+1)); continue; }
    ci="$(entry "$archive")"; [ -n "$ci" ] || continue
    title="$(unzip -p "$archive" "$ci" | TAG=Title perl -0777 -ne '$t=$ENV{TAG}; print $1 if m{<$t>(.*?)</$t>}s')"
    meta="$(unzip -p "$archive" "$ci" | TAG=Number perl -0777 -ne '$t=$ENV{TAG}; print $1 if m{<$t>(.*?)</$t>}s')"; file="$(chapter_no "$archive")"
    if [ -n "$file" ]; then
      [ -z "$meta" ] || [ "$(perl -e 'print 0 + shift' "$meta")" = "$file" ] || { printf 'NUMBER_MISMATCH\t%s\n' "$archive"; failures=$((failures+1)); }
      if is_text_chapter "$(basename "$archive" .cbz)"; then [ -n "$title" ] || { printf 'MISSING_TEXT_TITLE\t%s\n' "$archive"; failures=$((failures+1)); }; else [ -z "$title" ] || { printf 'ORDINARY_CHAPTER_HAS_TITLE\t%s\n' "$archive"; failures=$((failures+1)); }; fi
    elif series_has_numbered_sibling "$archive"; then
      [ "${meta:-}" = 1 ] || { printf 'FIRST_CHAPTER_NUMBER_MISMATCH\t%s\n' "$archive"; failures=$((failures+1)); }
      if ! is_text_series "$archive"; then [ -z "$title" ] || { printf 'FIRST_CHAPTER_HAS_TITLE\t%s\n' "$archive"; failures=$((failures+1)); }; fi
    elif ! is_text_series "$archive"; then [ -z "$meta" ] || { printf 'ONESHOT_HAS_NUMBER\t%s\n' "$archive"; failures=$((failures+1)); }; fi
  done < <(find "$root" -type f -iname '*.cbz' -print0)
  printf 'AUDIT checked=%d failures=%d\n' "$checked" "$failures"; [ "$failures" -eq 0 ]
}
case "${1:-}" in
  --normalize) [ "$#" -eq 2 ] || die 'usage: --normalize FILE'; normalize "$2" ;;
  --repair) [ "$#" -eq 2 ] || die 'usage: --repair FILE'; repair "$2" ;;
  --audit) [ "$#" -eq 2 ] || die 'usage: --audit LIBRARY'; audit "$2" ;;
  *) die "usage: $0 {--normalize FILE|--repair FILE|--audit LIBRARY}" ;;
esac
