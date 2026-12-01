#!/bin/bash
# Runs TRex (interactive/RPC mode) and the GUI side by side. If either one exits, the
# container stops, and Docker's restart policy (unless-stopped) brings both back.
set -u
cd "${TREX_DIR:-/opt/trex}"
# TREX_PORTS=4 (default): two loopback pairs 0<->1 and 2<->3, so port groups (#21, #23) and
# parallel profiles can be tried; 2 = one pair.
CFG=/etc/trex_cfg.yaml
[ "${TREX_PORTS:-4}" = "4" ] && CFG=/etc/trex_cfg_4.yaml
./t-rex-64 -i --software -c 1 --iom 0 --cfg "$CFG" &
trex=$!
/opt/trex-gui/venv/bin/trex-gui &
gui=$!
trap 'kill -TERM "$trex" "$gui" 2>/dev/null; wait; exit 0' TERM INT
wait -n "$trex" "$gui"
echo "TRex-Demo: a process exited; stopping so Docker restarts the container" >&2
kill -TERM "$trex" "$gui" 2>/dev/null
wait
exit 1
