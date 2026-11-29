#!/bin/sh
# See Dockerfile. Runs forever; prints only when it changes something.
B=/proc/sys/fs/binfmt_misc
[ -e "$B/register" ] || mount -t binfmt_misc binfmt_misc "$B" 2>/dev/null
case "$(uname -m)" in x86_64|amd64) echo "x86_64 host: nothing to do"; native=1 ;; *) native=0 ;; esac
trap 'exit 0' TERM INT

check() {
  [ "$native" = 1 ] && return
  # remove x86_64 handlers that lack the P (preserve-argv0) flag
  for f in "$B"/qemu-x86_64 "$B"/x86_64; do
    [ -e "$f" ] || continue
    if ! grep -q '^flags: .*P' "$f"; then
      echo "removing $(basename "$f") (flags: $(sed -n 's/^flags: //p' "$f"), no preserve-argv0)"
      echo -1 > "$f"
    fi
  done
  if [ ! -e "$B/x86_64" ] && [ ! -e "$B/qemu-x86_64" ]; then
    echo "registering x86_64 emulation (tonistiigi/binfmt)"
    /usr/bin/binfmt --install amd64 >/dev/null
  fi
}

while :; do
  check
  sleep 60 &
  wait $!
done
