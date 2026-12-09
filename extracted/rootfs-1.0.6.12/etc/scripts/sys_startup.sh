#!/bin/sh
#
echo -n 'EMIF Controller and DDR PHY in ' && cat /proc/avalanche/ddr_sync_state
# Start up DOCSIS
runall -U 4 $1
