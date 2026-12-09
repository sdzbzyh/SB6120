#! /bin/sh

if [ -f /var/tmp/c.tmp ]; then
    # Start shell
    rm -f /var/tmp/c.tmp;
    exec /bin/sh;
else
    # Start CLI
    if [ -f /usr/sbin/cli ]; then
        echo -n > /var/tmp/c.tmp;
        exec /usr/sbin/cli;
    else
        exec /bin/sh;
    fi
fi

