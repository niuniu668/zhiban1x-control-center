#!/bin/sh
UPG="${SAIR_WRAPPER_UPG:-/var/upgrade}"
LOG="$UPG/sair_wrapper.log"
PATCH_BIN="$UPG/sair.patched"
GOLDEN_BIN="$UPG/sair.v426.golden"

log() {
    echo "sair-wrapper $*" >> "$LOG" 2>/dev/null
}

if [ -n "$SAIR_WRAPPER_BIN" ]; then
    exec "$SAIR_WRAPPER_BIN" "$@"
fi

if [ -f "$UPG/DISABLE_SAIR_PATCH" ]; then
    log "DISABLE_SAIR_PATCH present -> exec golden"
    exec "$GOLDEN_BIN" "$@"
fi

if [ ! -x "$PATCH_BIN" ] || [ ! -x "$GOLDEN_BIN" ]; then
    log "patched/golden missing -> exec golden"
    exec "$GOLDEN_BIN" "$@"
fi

ALIVE="$UPG/.sair_patch_alive"
HAPPEN="$UPG/.sair_patch_happened"
CNT="$UPG/.sair_patch_crash"
healthy=0
if [ -f "$ALIVE" ]; then
    rm -f "$ALIVE"
    healthy=1
fi
if [ -f "$UPG/.boot_alive_marker" ]; then
    healthy=1
fi
if [ "$healthy" = "1" ]; then
    echo 0 > "$CNT"
elif [ -f "$HAPPEN" ]; then
    c=$(cat "$CNT" 2>/dev/null || echo 0)
    case "$c" in *[!0-9]*) c=0 ;; esac
    c=$((c + 1))
    echo "$c" > "$CNT"
    if [ "$c" -ge 2 ]; then
        log "short-boot x$c -> auto DISABLE_SAIR_PATCH, exec golden"
        touch "$UPG/DISABLE_SAIR_PATCH"
        exec "$GOLDEN_BIN" "$@"
    fi
else
    echo 0 > "$CNT"
fi
touch "$HAPPEN"
if [ -z "$SAIR_WRAPPER_NO_ALIVE_TIMER" ]; then
    ( sleep 120 && touch "$ALIVE" ) >/dev/null 2>&1 &
fi

log "exec patched uptime=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)"
exec "$PATCH_BIN" "$@"
