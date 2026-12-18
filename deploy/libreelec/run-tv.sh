#!/bin/sh
set -eu
BASE=${IPTV_BASE:-/storage/iptv-thuis}
BOOT_ID=$(cat /proc/sys/kernel/random/boot_id)
# kodi-once contains the boot in which the administrator requested a reboot.
# Only a different kernel boot consumes it; app/container restarts do not.
if [ -f "$BASE/kodi-once" ] && [ "$(cat "$BASE/kodi-once")" != "$BOOT_ID" ]; then
    rm -f "$BASE/kodi-once" "$BASE/kodi-control-ready"
    trap 'touch "$BASE/enabled"' EXIT
    rm -f "$BASE/enabled"
    # Kodi's condition normally skips it while IPTV is enabled. Restore the
    # flag immediately after start so the next boot always opens IPTV again.
    if systemctl start kodi.service; then
        touch "$BASE/enabled"
        trap - EXIT
        exit 0
    fi
    touch "$BASE/enabled"
    trap - EXIT
fi
DOCKER=/storage/.kodi/addons/service.system.docker/bin/docker
restore_kodi() {
    rm -f /storage/iptv-thuis/enabled
    systemctl start kodi.service
}
trap 'rm -f "$BASE/kodi-control-ready"; "$DOCKER" stop -t 5 iptv-thuis-tv >/dev/null 2>&1 || true; exit 0' TERM INT
if ! "$DOCKER" start iptv-thuis-tv; then
    restore_kodi
    exit 1
fi
# Give Xorg and the app time to start before declaring this boot successful.
attempt=0
while [ "$attempt" -lt 60 ]; do
    health=$("$DOCKER" inspect --format '{{.State.Health.Status}}' iptv-thuis-tv 2>/dev/null || true)
    [ "$health" != healthy ] || break
    if [ "$("$DOCKER" inspect --format '{{.State.Running}}' iptv-thuis-tv)" != true ]; then break; fi
    attempt=$((attempt + 1))
    sleep 2
done
if [ "$health" != healthy ]; then
    "$DOCKER" stop -t 5 iptv-thuis-tv || true
    restore_kodi
    exit 1
fi
printf '%s\n' "$BOOT_ID" > "$BASE/kodi-control-ready"
while [ "$("$DOCKER" inspect --format '{{.State.Running}}' iptv-thuis-tv)" = true ]; do
    if [ -f "$BASE/kodi-once" ]; then
        # Let the administrator's HTTP response reach the browser first.
        sleep 3
        if systemctl reboot; then
            # Wait for systemd to terminate this service during shutdown.
            while :; do sleep 1; done
        fi
        rm -f "$BASE/kodi-once"
    fi
    health=$("$DOCKER" inspect --format '{{.State.Health.Status}}' iptv-thuis-tv)
    [ "$health" != unhealthy ] || break
    sleep 10
done
rm -f "$BASE/kodi-control-ready"
"$DOCKER" stop -t 5 iptv-thuis-tv || true
restore_kodi
exit 1
