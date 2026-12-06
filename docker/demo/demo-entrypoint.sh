#!/bin/bash
# Runs TRex's daemon (trex_daemon_server) and the GUI side by side. TRex itself is started
# and stopped from the GUI through the daemon, in STL or ASTF mode (#30, D-027). If the
# daemon or the GUI exits, the container stops and Docker's restart policy brings it back.
set -u
cd "${TREX_DIR:-/opt/trex}"
# TREX_PORTS=4 (default): two loopback pairs 0<->1 and 2<->3, so port groups (#21, #23) and
# parallel profiles can be tried; 2 = one pair. The GUI passes the file when it starts TRex.
CFG=/etc/trex_cfg.yaml
[ "${TREX_PORTS:-4}" = "4" ] && CFG=/etc/trex_cfg_4.yaml
# the server entry for this container, with its daemon (added when missing, or filled in)
if [ -z "${TREX_GUI_SEED_SERVERS:-}" ]; then
  export TREX_GUI_SEED_SERVERS="TRex-Demo (this container)=127.0.0.1|daemon=8090,mode=ASTF,cfg=${CFG},cores=1,software"
fi
mkdir -p /var/log/trex
./trex_daemon_server start-live &
daemon=$!
/opt/trex-gui/venv/bin/trex-gui &
gui=$!
trap 'kill -TERM "$daemon" "$gui" 2>/dev/null; pkill -TERM -f _t-rex-64 2>/dev/null; wait; exit 0' TERM INT
wait -n "$daemon" "$gui"
echo "TRex-Demo: a process exited; stopping so Docker restarts the container" >&2
kill -TERM "$daemon" "$gui" 2>/dev/null
pkill -TERM -f _t-rex-64 2>/dev/null
wait
exit 1
