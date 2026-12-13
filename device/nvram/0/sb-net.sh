#!/bin/sh
# /nvram/0/sb-net.sh -- last-resort address keeper.  Nothing else.
#
# History, because this file used to be the reason ethauto was dead on hardware:
#
#   old (2026-12-12): every 10 seconds -> killall -9 udhcpd, kill -9 every
#   'init.d/ethauto', then ifconfig lan0 192.168.3.200 again.  That was a *safety
#   clamp*: back then ethauto's only reachable outcome on this box was "no lease,
#   no peer -> become a DHCP server", which would have fought the home router, and
#   its watch_loop kept re-asserting 192.168.100.1 over the pinned 3.200.
#   The clamp worked, but it also killed the good logic (follow / autonet) at the
#   same time (0059).
#
#   new (r66/r67): ethauto is allowed to live.  This script only fills a hole:
#     * it never kills anything;
#     * it waits 90 s so ethauto can do its job first;
#     * if lan0 still has no IPv4 address and ethauto is gone, it restarts ethauto
#       (`ethauto autonet`, r66+) and only then falls back to the fixed address in
#       /nvram/ethauto.static;
#     * it stays resident instead of retiring, because "ethauto died of OOM an hour
#       after boot" is exactly when you need the last resort.
#
#   /nvram/ethauto.static is only a switch + fallback value:
#     "192.168.3.200 255.255.255.0 192.168.3.1"
#   Delete it and this script does nothing at all.
#
CFG=/nvram/ethauto.static
LOG=/var/tmp/sb-net.log

log() { echo "$(date) $*" >> "$LOG" 2>/dev/null; }

has_ip() {
    /sbin/ifconfig lan0 2>/dev/null | grep -qa "inet addr:"
}

ethauto_alive() {
    ps 2>/dev/null | grep -E 'init\.d/ethauto|/sbin/ethauto' | grep -v grep >/dev/null
    return $?
}

apply() {
    IP=; MASK=; GW=
    read IP MASK GW < "$CFG" 2>/dev/null
    [ -z "$IP" ] && return 1
    /sbin/ifconfig lan0 "$IP" netmask "$MASK" up 2>/dev/null
    /sbin/ifconfig lan0:0 192.168.100.1 netmask 255.255.255.0 up 2>/dev/null
    if [ -n "$GW" ]; then
        /sbin/route del default 2>/dev/null
        /sbin/route add default gw "$GW" 2>/dev/null
    fi
    log "fallback applied $IP/$MASK gw ${GW:-none}"
    return 0
}

case "$1" in
    once)
        [ -r "$CFG" ] || exit 0
        apply
        exit 0
        ;;
esac

[ -r "$CFG" ] || exit 0

# pcd needs ~35 s to create lan0, and ethauto probes DHCP for up to 20 s after that.
sleep 90

while :; do
    if has_ip; then
        sleep 30
        continue
    fi
    if ethauto_alive; then
        log "lan0 has no address but ethauto is alive -> wait one more round"
        sleep 30
        continue
    fi
    log "lan0 has no address and ethauto is gone -> restart it"
    if [ -x /etc/init.d/ethauto ]; then
        /etc/init.d/ethauto autonet >> "$LOG" 2>&1
    fi
    has_ip || apply
    sleep 30
done
