# check=skip=FromPlatformFlagConstDisallowed
# TRex v3.08 test server: software mode, ports 0<->1 looped via memif. For API tests only.
# Upstream: https://trex-tgn.cisco.com/trex/release/  (see DECISIONS.md D-009)
FROM --platform=linux/amd64 ubuntu:22.04

ARG TREX_VERSION=v3.08
ENV DEBIAN_FRONTEND=noninteractive TREX_DIR=/opt/trex

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates wget python3 python3-distutils iproute2 pciutils kmod \
        netbase procps zlib1g libelf1 libnuma1 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p ${TREX_DIR} \
    && wget -q -O /tmp/trex.tgz https://trex-tgn.cisco.com/trex/release/${TREX_VERSION}.tar.gz \
    && tar -xzf /tmp/trex.tgz -C ${TREX_DIR} --strip-components=1 \
    && rm /tmp/trex.tgz

COPY trex_cfg.yaml /etc/trex_cfg.yaml
COPY trex_cfg_4.yaml /etc/trex_cfg_4.yaml
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

WORKDIR ${TREX_DIR}
# 4501: JSON-RPC (ZMQ REQ/REP), 4500: async publisher (ZMQ PUB), 8090: trex_daemon_server
EXPOSE 4500 4501 8090
ENTRYPOINT ["/entrypoint.sh"]
