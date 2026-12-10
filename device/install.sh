#!/bin/sh
# Install the web console onto the modem (run it ON the device, as root).
#
#   ./install.sh            # keep the factory web server, start ours on 8080 if possible
#   ./install.sh --replace  # kill the factory web server and take over port 80
#
# Everything lives on the writable /nvram partition, so a factory reset /
# reflash of the rootfs removes it again.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DST=/nvram/www
REPLACE=0
[ "$1" = "--replace" ] && REPLACE=1

echo "== installing to $DST"
mkdir -p "$DST/cgi-bin" "$DST/bin"
cp "$HERE/www/index.html" "$DST/index.html"
cp "$HERE/www/cgi-bin/api" "$DST/cgi-bin/api"
cp "$HERE/www/cgi-bin/eth" "$DST/cgi-bin/eth"
for f in "$HERE"/www/climenu-*.htm; do [ -f "$f" ] && cp "$f" "$DST/"; done
chmod 755 "$DST/cgi-bin/api" "$DST/cgi-bin/eth"
if [ -f "$HERE/src/sbflash" ]; then
    cp "$HERE/src/sbflash" "$DST/bin/sbflash"
    chmod 755 "$DST/bin/sbflash"
    echo "== sbflash installed ($DST/bin/sbflash)"
else
    echo "!! no sbflash binary next to install.sh - flashing will be disabled"
    echo "   (build it with device/src/build.sh on your PC)"
fi

echo "== looking for a running web server"
OLD=$(ps 2>/dev/null | grep -v grep | grep ti_webserver | awk '{print $1}')
if [ -n "$OLD" ] && [ "$REPLACE" = "1" ]; then
    echo "   killing factory web server (pid $OLD)"
    kill $OLD 2>/dev/null || true
    sleep 1
elif [ -n "$OLD" ]; then
    echo "   factory web server is running (pid $OLD); use --replace to take port 80"
    echo "   starting ours anyway - if it fails, run: ./install.sh --replace"
fi

echo "== starting web console"
nohup /usr/sbin/ti_webserver -plugin libhttp_plugin.so -d "$DST" -c cgi-bin \
      >/var/tmp/websrv.log 2>&1 &
sleep 2
if ps 2>/dev/null | grep -v grep | grep -q ti_webserver; then
    echo "== running. open http://192.168.100.1/  (log: /var/tmp/websrv.log)"
else
    echo "!! failed to start, see /var/tmp/websrv.log"
    cat /var/tmp/websrv.log 2>/dev/null
fi
