#!/bin/bash
# Runs TRex (interactive/RPC mode) and the GUI side by side. If either one exits, the
# container stops, and Docker's restart policy (unless-stopped) brings both back.
set -u
cd "${TREX_DIR:-/opt/trex}"
./t-rex-64 -i --software -c 1 --iom 0 --cfg /etc/trex_cfg.yaml &
trex=$!
/opt/trex-gui/venv/bin/trex-gui &
gui=$!
trap 'kill -TERM "$trex" "$gui" 2>/dev/null; wait; exit 0' TERM INT
wait -n "$trex" "$gui"
echo "TRex-Demo: a process exited; stopping so Docker restarts the container" >&2
kill -TERM "$trex" "$gui" 2>/dev/null
wait
exit 1
