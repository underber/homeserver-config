#!/usr/bin/env bash
# If the Wi-Fi gateway stops answering, try to reconnect automatically.
set -uo pipefail

IFACE="wlp1s0"
STATE="/var/lib/wifi-watchdog/state"
mkdir -p "$(dirname "$STATE")"
topic="$(grep -oE 'homeserver-alerts-[a-z0-9]+' /home/volkh/srv/docker/monitoring/docker-compose.yml | head -1)"
notify() {
    [[ -n "$topic" ]] && curl -fsS -m 10 -H "Title: Wi-Fi watchdog" -d "$1" "http://127.0.0.1:8089/$topic" >/dev/null || true
}

gw="$(ip route show default dev "$IFACE" 2>/dev/null | awk '{print $3}' | head -1)"
if [[ -n "$gw" ]] && ping -c 3 -W 2 -I "$IFACE" "$gw" >/dev/null 2>&1; then
    if [[ "$(cat "$STATE" 2>/dev/null)" == "down" ]]; then
        echo "wifi recovered"
        notify "Wi-Fi connection recovered"
    fi
    echo ok > "$STATE"
    exit 0
fi

echo "gateway unreachable, reconnecting $IFACE" >&2
echo down > "$STATE"
nmcli device disconnect "$IFACE" >/dev/null 2>&1 || true
sleep 3
nmcli device connect "$IFACE" >/dev/null 2>&1 || true
sleep 10
gw="$(ip route show default dev "$IFACE" 2>/dev/null | awk '{print $3}' | head -1)"
if [[ -n "$gw" ]] && ping -c 3 -W 2 -I "$IFACE" "$gw" >/dev/null 2>&1; then
    echo "wifi reconnected"
    echo ok > "$STATE"
    notify "Wi-Fi was down and has been reconnected automatically"
else
    echo "wifi still down after reconnect attempt" >&2
    exit 1
fi
