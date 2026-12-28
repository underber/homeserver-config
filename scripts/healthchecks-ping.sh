#!/usr/bin/env bash
# Ping an external dead-man switch (e.g. healthchecks.io) every 5 minutes.
# If the whole house/server goes down, pings stop and the external service
# notifies the phone. Configure HC_PING_URL in /etc/healthchecks.env.
set -uo pipefail

ENV_FILE="/etc/healthchecks.env"
STATE_FILE="/var/lib/homeserver-healthcheck/state"

if [[ ! -r "$ENV_FILE" ]]; then
    echo "healthchecks: $ENV_FILE not readable, skipping"
    exit 0
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
if [[ -z "${HC_PING_URL:-}" || "$HC_PING_URL" == *REPLACE-ME* ]]; then
    echo "healthchecks: HC_PING_URL not configured yet, skipping"
    exit 0
fi

state="$(cat "$STATE_FILE" 2>/dev/null || echo UNKNOWN)"
if [[ "$state" == "OK" ]]; then
    curl -fsS -m 10 --retry 3 -o /dev/null "$HC_PING_URL" \
        && echo "healthchecks: ping ok" \
        || echo "healthchecks: ping FAILED" >&2
else
    curl -fsS -m 10 --retry 3 -o /dev/null "${HC_PING_URL}/fail" \
        && echo "healthchecks: reported fail (state=$state)" \
        || echo "healthchecks: fail-report FAILED" >&2
fi
