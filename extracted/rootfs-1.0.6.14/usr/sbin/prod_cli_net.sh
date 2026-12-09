#! /bin/sh

echo "<<< LINK STATUS >>>"
cat /proc/avalanche/cpmac_link

echo "<<< ROUTE TABLE >>>"
route

echo "<<< ARP TABLE >>>"
arp -n

echo "<<< NETWORKING STATISTICS >>>"
cat /proc/net/dev

echo "<<< PROTOCOL STATISTICS >>>"
cat /proc/net/protocols

echo "<<< DOCSIS BRIDGE INFO >>>"
cat /proc/net/dbrctl/show

echo "<<<< DOCSIS BRIDGE COUNTERS >>>"
cat /proc/net/dbrctl/counters
cat /proc/net/dbrctl/mcastmac

echo "<<< INTERFACE CONFIGURATION >>>"
ifconfig
