#!/bin/sh
set -e
cd "${TREX_DIR}"
# -i: interactive/RPC mode (STL); --software: no HW flow rules; -c 1: one DP core;
# --iom 0: no console dashboard. Extra args are appended (e.g. --help).
exec ./t-rex-64 -i --software -c 1 --iom 0 --cfg /etc/trex_cfg.yaml "$@"
