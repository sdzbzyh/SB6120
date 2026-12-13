#!/bin/sh
# /nvram/0/sb-net.sh -- fallback address, nothing else.
#
# r66 rewrite.  The old version did this every 10 seconds:
#
#     killall -9 udhcpd
#     ps | grep 'init.d/ethauto' | kill -9        <-- killed our own logic
#     ifconfig lan0 192.168.3.200 ...
#
# On the real box that meant ethauto lived 18 seconds and then died, so every
# "follow the upstream / try DHCP / re-judge the role" path in ethauto was dead
# code on hardware (0059).  It also re-asserted 192.168.3.200 twice a minute, so
# even a successful DHCP lease would have been overwritten.
#
# New contract: sb-net only fills the hole.  It never kills anything, it waits
# long enough for ethauto to finish, and it retires itself for good as soon as
# ethauto reports it owns the interface (/var/tmp/net.owned).
#
#   * no /nvram/ethauto.static  -> exit immediately (switch stays as before)
#   * ethauto owns lan0        -> exit, this script is done forever
#   * lan0 has an address      -> do nothing this round
#   * lan0 has no address      -> apply the fixed address from ethauto.static
#
CFG=/nvram/ethauto.static
OWNED=/var/tmp/net.owned
LOG=/var/tmp/sb-net.log

log() { echo "$(date) $*" >> "$LOG" 2>/dev/null; }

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

# ethauto needs ~35 s for pcd to bring lan0 up, plus its own probe window.
sleep 90

while :; do
    [ -f "$OWNED" ] && { log "ethauto owns lan0 -> sb-net retires"; exit 0; }
    if ! /sbin/ifconfig lan0 2>/dev/null | grep -qa "inet addr:"; then
        apply
    fi
    sleep 30
done
