#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NORMALIZER="$ROOT/scripts/manga-cbz-normalize.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export MANGA_NORMALIZE_BACKUP_DIR="$TMP/backups"
mkdir -p "$TMP/library/作品" "$TMP/library/幽霊少女" "$TMP/library/単巻" "$TMP/library/順次"
make_cbz() {
  local out="$1" title="$2" series="$3" number="$4" dir
  dir="$(mktemp -d -p "$TMP")"
  printf 'page\n' > "$dir/001.txt"
  printf '<ComicInfo>\n<Title>%s</Title>\n<Series>%s</Series>\n<Number>%s</Number>\n</ComicInfo>\n' "$title" "$series" "$number" > "$dir/ComicInfo.xml"
  (cd "$dir" && zip -q "$out" 001.txt ComicInfo.xml)
  rm -rf "$dir"
}
value() {
  local archive="$1" tag="$2" ci
  ci="$(unzip -Z1 "$archive" | sed -n '/[Cc]omic[Ii]nfo\.xml$/{p;q;}')"
  unzip -p "$archive" "$ci" | TAG="$tag" perl -0777 -ne '$t=$ENV{TAG}; print $1 if m{<$t>(.*?)</$t>}s'
}
assert_eq() { [ "$1" = "$2" ] || { printf 'FAIL expected=%q actual=%q\n' "$2" "$1" >&2; exit 1; }; }
ordinary="$TMP/library/作品/作品 c001.cbz"
part="$TMP/library/作品/作品 c002 後編.cbz"
continuation="$TMP/library/幽霊少女/幽霊少女 c002 _続.cbz"
oneshot="$TMP/library/単巻/単巻.cbz"
make_cbz "$ordinary" '作品 第一話' '作品' 9
make_cbz "$part" '作品 後編' '作品' 3
make_cbz "$continuation" '幽霊少女_続' '幽霊少女' 3
make_cbz "$oneshot" '単巻' '単巻' 1
"$NORMALIZER" --normalize "$ordinary" >/dev/null
"$NORMALIZER" --normalize "$part" >/dev/null
"$NORMALIZER" --normalize "$continuation" >/dev/null
"$NORMALIZER" --normalize "$oneshot" >/dev/null
assert_eq "$(value "$ordinary" Title)" ''
assert_eq "$(value "$ordinary" Number)" 1
assert_eq "$(value "$part" Title)" '後編'
assert_eq "$(value "$part" Number)" 2
assert_eq "$(value "$continuation" Title)" '続'
assert_eq "$(value "$continuation" Number)" 2
assert_eq "$(value "$oneshot" Title)" '単巻'
assert_eq "$(value "$oneshot" Number)" ''
before="$(sha256sum "$ordinary" | awk '{print $1}')"
"$NORMALIZER" --normalize "$ordinary" >/dev/null
after="$(sha256sum "$ordinary" | awk '{print $1}')"
assert_eq "$after" "$before"
sequential_first="$TMP/library/順次/順次.cbz"
sequential_second="$TMP/library/順次/順次 c002.cbz"
make_cbz "$sequential_first" '順次' '順次' 1
"$NORMALIZER" --normalize "$sequential_first" >/dev/null
assert_eq "$(value "$sequential_first" Number)" ''
make_cbz "$sequential_second" '順次2' '順次' 2
"$NORMALIZER" --normalize "$sequential_first" >/dev/null
"$NORMALIZER" --normalize "$sequential_second" >/dev/null
assert_eq "$(value "$sequential_first" Number)" 1
assert_eq "$(value "$sequential_first" Title)" ''
assert_eq "$(value "$sequential_second" Number)" 2
assert_eq "$(value "$sequential_second" Title)" ''
"$NORMALIZER" --audit "$TMP/library" >/dev/null
printf 'All manga CBZ normalization tests passed.\n'
