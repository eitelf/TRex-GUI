#!/bin/sh
# Verify a Linux install done with the README steps (#13). Run as root after
# `systemctl enable --now trex-gui`. Used by CI (job "linux-install") and for manual checks.
# Optional: TREX_HOST=<reachable TRex server> also verifies a real connect.
set -eu

fail() { echo "FAIL: $*" >&2; journalctl -u trex-gui --no-pager -n 50 >&2 || true; exit 1; }
ok() { echo "ok: $*"; }
wait_http() { # url [curl options]
  url=$1; shift
  for _ in $(seq 1 30); do curl -fsS "$@" "$url" >/dev/null 2>&1 && return 0; sleep 1; done
  return 1
}
envfile=/etc/trex-gui/trex-gui.env

# --- service, user, capabilities -------------------------------------------------------
systemctl is-active --quiet trex-gui || fail "service not active"
ok "service active"
pid=$(systemctl show -p MainPID --value trex-gui)
[ "$(ps -o user= -p "$pid" | tr -d ' ')" = "trex-gui" ] || fail "not running as trex-gui"
ok "runs as user trex-gui (pid $pid)"
capeff=$(awk '/^CapEff/ {print $2}' "/proc/$pid/status")
[ "$capeff" = "0000000000000400" ] || fail "unexpected capabilities CapEff=$capeff"
ok "only CAP_NET_BIND_SERVICE (CapEff=$capeff)"

# --- HTTP on port 80 ---------------------------------------------------------------------
wait_http http://127.0.0.1/api/health || fail "no HTTP on port 80"
curl -fsS http://127.0.0.1/ | grep -q "<title>TRex GUI</title>" || fail "UI not served on port 80"
ok "UI and API on http://:80"
api() { curl -sS -H 'Content-Type: application/json' "$@"; }
json_id() { python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'; }
# server database (#18): a server on a closed port must fail with connection_failed
sid=$(api -d '{"name":"verify: closed port","host":"127.0.0.1","sync_port":4599}' http://127.0.0.1/api/servers | json_id)   || fail "cannot add a server to the database"
code=$(curl -s -o /tmp/connect.json -w '%{http_code}' -X POST "http://127.0.0.1/api/servers/$sid/connect")
grep -q '"connection_failed"' /tmp/connect.json || fail "TRex client not usable ($code): $(cat /tmp/connect.json)"
ok "TRex client loads (connect to a closed port -> connection_failed)"
[ "$(stat -c '%U' /var/lib/trex-gui/servers.json)" = "trex-gui" ] || fail "server database not persisted"
ok "server database persisted in /var/lib/trex-gui/servers.json"
curl -fsS -X DELETE "http://127.0.0.1/api/servers/$sid" || fail "cannot delete a server"
if [ -n "${TREX_HOST:-}" ]; then
  sid=$(api -d "{\"name\":\"verify: $TREX_HOST\",\"host\":\"$TREX_HOST\",\"sync_timeout\":10}" http://127.0.0.1/api/servers | json_id)
  curl -fsS -X POST "http://127.0.0.1/api/servers/$sid/connect" | grep -q '"version":"v3' || fail "connect to $TREX_HOST"
  curl -fsS -X POST "http://127.0.0.1/api/servers/$sid/disconnect"
  curl -fsS -X DELETE "http://127.0.0.1/api/servers/$sid"
  ok "connected to TRex at $TREX_HOST"
fi
curl -fsS http://127.0.0.1/api/profiles | grep -q '"name":"udp_1pkt_simple.py"' || fail "TRex examples missing from the profile library"
ok "profile library lists the TRex examples"
if [ -n "${TREX_HOST:-}" ]; then
  curl -fsS -H 'Content-Type: application/json' -d "{\"host\":\"$TREX_HOST\",\"sync_timeout\":10}" \
    http://127.0.0.1/api/session/connect | grep -q '"version":"v3' || fail "connect to $TREX_HOST"
  curl -fsS -X POST http://127.0.0.1/api/session/disconnect
  ok "connected to TRex at $TREX_HOST"
fi

# --- HTTPS with the default self-signed certificate ---------------------------------------
sed -i 's/^#\?TREX_GUI_HTTPS=.*/TREX_GUI_HTTPS=1/' "$envfile"
systemctl restart trex-gui
wait_http https://127.0.0.1/api/health -k || fail "no HTTPS on port 443"
curl -fsSk https://127.0.0.1/ | grep -q "<title>TRex GUI</title>" || fail "UI not served on 443"
loc=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "http://127.0.0.1/api/docs?x=1")
[ "$loc" = "308 https://127.0.0.1/api/docs?x=1" ] || fail "port 80 redirect: $loc"
ok "HTTPS on :443, http://:80 redirects ($loc)"
cert=/var/lib/trex-gui/self-signed-cert.pem
key=/var/lib/trex-gui/self-signed-key.pem
[ -f "$cert" ] || fail "self-signed certificate missing"
[ "$(stat -c '%U %a' "$key")" = "trex-gui 600" ] || fail "key ownership/mode: $(stat -c '%U %a' "$key")"
echo | openssl s_client -connect 127.0.0.1:443 2>/dev/null | grep -q "TRex GUI (self-signed)" \
  || fail "served certificate is not the self-signed one"
ok "self-signed certificate in /var/lib/trex-gui (key 600, owner trex-gui)"

# --- HTTPS with a custom certificate --------------------------------------------------------
install -d -m 750 -o root -g trex-gui /etc/trex-gui/tls
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=custom.lab.example" \
  -keyout /etc/trex-gui/tls/privkey.pem -out /etc/trex-gui/tls/fullchain.pem 2>/dev/null
chown root:trex-gui /etc/trex-gui/tls/privkey.pem && chmod 640 /etc/trex-gui/tls/privkey.pem
sed -i 's|^#\?TREX_GUI_TLS_CERT=.*|TREX_GUI_TLS_CERT=/etc/trex-gui/tls/fullchain.pem|; s|^#\?TREX_GUI_TLS_KEY=.*|TREX_GUI_TLS_KEY=/etc/trex-gui/tls/privkey.pem|' "$envfile"
systemctl restart trex-gui
wait_http https://127.0.0.1/api/health -k || fail "no HTTPS with custom certificate"
echo | openssl s_client -connect 127.0.0.1:443 2>/dev/null | grep -q "CN *= *custom.lab.example" \
  || fail "custom certificate not served"
ok "custom certificate served"

# --- restore the defaults (HTTP only) ----------------------------------------------------
sed -i 's/^TREX_GUI_HTTPS=1/#TREX_GUI_HTTPS=1/; s|^TREX_GUI_TLS_CERT=|#TREX_GUI_TLS_CERT=|; s|^TREX_GUI_TLS_KEY=|#TREX_GUI_TLS_KEY=|' "$envfile"
systemctl restart trex-gui
wait_http http://127.0.0.1/api/health || fail "HTTP after restore"
echo "ALL CHECKS PASSED"
