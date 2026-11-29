# Keeps a working x86_64 emulator registered on ARM64 hosts (Apple Silicon, Windows on ARM).
# binfmt registrations live in the Docker VM's kernel and are lost on every Docker restart.
# This container (restart: always) checks every 60 s:
#  - Docker Desktop 29.9 on Windows ARM64 registers its own "qemu-x86_64" handler WITHOUT the
#    P (preserve-argv0) flag. It breaks Ubuntu-based x86_64 images (e.g. `bash` runs as
#    `locale-check`), so it is removed (verified 2026-11-29, DECISIONS.md D-016).
#  - if no x86_64 handler is left, tonistiigi/binfmt registers one (flags POCF).
# On x86_64 hosts there is nothing to do; the checks are harmless.
# tonistiigi/binfmt: binfmt/e29e7d7 qemu/v10.2.3, pinned by digest
FROM tonistiigi/binfmt@sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0 AS binfmt
FROM busybox:1.37
COPY --from=binfmt /usr/bin/ /usr/bin/
COPY keep-binfmt.sh /keep-binfmt.sh
RUN sed -i 's/\r$//' /keep-binfmt.sh && chmod +x /keep-binfmt.sh
ENTRYPOINT ["/keep-binfmt.sh"]
