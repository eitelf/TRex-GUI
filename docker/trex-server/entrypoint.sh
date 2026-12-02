#!/bin/sh
set -e
cd "${TREX_DIR}"
# "daemon": run TRex's official trex_daemon_server (JSON-RPC, port 8090) instead of TRex. It
# starts/stops t-rex-64 in STL or ASTF mode on request from the GUI (#30).
if [ "${1:-}" = "daemon" ]; then
  mkdir -p /var/log/trex
  exec ./trex_daemon_server start-live
fi
# TREX_PORTS=4 selects two loopback pairs (0<->1, 2<->3) instead of one (#21).
CFG=/etc/trex_cfg.yaml
[ "${TREX_PORTS:-2}" = "4" ] && CFG=/etc/trex_cfg_4.yaml
# -i: interactive/RPC mode (STL); --software: no HW flow rules; -c 1: one DP core;
# --iom 0: no console dashboard. Extra args are appended (e.g. --help).
exec ./t-rex-64 -i --software -c 1 --iom 0 --cfg "$CFG" "$@"
