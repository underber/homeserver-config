#!/usr/bin/env bash
# Weekly SMART check for the SSD (and USB HDD if it answers), notify via ntfy on problems.
set -uo pipefail

topic="$(grep -oE 'homeserver-alerts-[a-z0-9]+' /home/volkh/srv/docker/monitoring/docker-compose.yml | head -1)"
notify() {
    [[ -n "$topic" ]] && curl -fsS -m 10 -H "Title: SMART check" -d "$1" "http://127.0.0.1:8089/$topic" >/dev/null || true
}

problems=""
for dev in /dev/sdb /dev/sda; do
    out="$(smartctl -H -A "$dev" 2>/dev/null || smartctl -d sat -H -A "$dev" 2>/dev/null || true)"
    if [[ -z "$out" ]] || ! grep -q "SMART" <<<"$out"; then
        echo "$dev: SMART unavailable (USB bridge may not pass through)"
        continue
    fi
    health="$(grep -E "overall-health|SMART Health Status" <<<"$out" | head -1)"
    echo "$dev: $health"
    grep -qiE "FAILED|FAIL" <<<"$health" && problems+="$dev health FAILED. "
    for attr in Reallocated_Sector_Ct Current_Pending_Sector Offline_Uncorrectable; do
        val="$(awk -v a="$attr" '$2==a {print $10}' <<<"$out")"
        [[ -n "$val" && "$val" != "0" ]] && problems+="$dev $attr=$val. "
    done
    wear="$(awk '$2=="Media_Wearout_Indicator" {print $4}' <<<"$out")"
    [[ -n "$wear" ]] && echo "$dev wearout indicator value: $wear"
    temp="$(awk '$2=="Temperature_Celsius" {print $10}' <<<"$out")"
    [[ -n "$temp" && "$temp" -ge 60 ]] && problems+="$dev temperature ${temp}C. "
done

if [[ -n "$problems" ]]; then
    echo "PROBLEMS: $problems" >&2
    notify "Disk SMART problems: $problems"
    exit 1
fi
echo "SMART check OK"
