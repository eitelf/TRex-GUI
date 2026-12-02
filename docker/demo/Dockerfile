# check=skip=FromPlatformFlagConstDisallowed
# TRex-Demo: TRex v3.08 server and TRex GUI in one container, for local testing/demos
# (issue #14, DECISIONS.md D-016). Build with: python scripts/trex_demo.py up
# Build context: repository root.

# --- UI: built natively on the build machine (fast), output is platform independent ------
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- TRex server image (docker/trex-server) + GUI in a venv ---------------------------------
FROM trex-gui/trex-server:3.08
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv \
    && rm -rf /var/lib/apt/lists/*
COPY backend /opt/trex-gui/backend
RUN python3 -m venv /opt/trex-gui/venv \
    && /opt/trex-gui/venv/bin/pip install --no-cache-dir --prefer-binary "/opt/trex-gui/backend[trex]"
COPY --from=ui /src/frontend/dist /opt/trex-gui/ui
COPY backend/tests/profiles /opt/trex-gui/profiles
COPY docker/demo/demo-entrypoint.sh /demo-entrypoint.sh
RUN sed -i 's/\r$//' /demo-entrypoint.sh && chmod +x /demo-entrypoint.sh && mkdir -p /profiles

ENV TREX_GUI_STATIC=/opt/trex-gui/ui \
    TREX_CLIENT_PATH=/opt/trex \
    TREX_GUI_DATA_DIR=/var/lib/trex-gui \
    TREX_GUI_HOST=0.0.0.0 \
    TREX_GUI_NO_BROWSER=1
# 80/443: GUI, 4501: TRex JSON-RPC, 4500: TRex async publisher, 8090: trex_daemon_server
EXPOSE 80 443 4500 4501 8090
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=3 \
  CMD python3 -c "import socket; [socket.create_connection(('127.0.0.1', p), 5).close() for p in (8090, 80)]"
ENTRYPOINT ["/demo-entrypoint.sh"]
