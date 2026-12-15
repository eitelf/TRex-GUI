# Install the GUI server

The GUI server (the bridge) serves the web UI and controls TRex. It runs on Linux, on the
TRex host or on a different host. These instructions are tested on Ubuntu 24.04. Other
distributions with systemd (Debian 12, RHEL/Rocky 9 and more) use the same procedure with
their own package manager. A CI job does steps 1 to 6 after each change (D-040).

The GUI runs as a **systemd service** with the user `trex-gui`. This user has no root
permissions. It has only the permission to use ports 80 and 443. The service starts when the
computer starts.

> **WARNING:** The GUI has no login. Use the GUI only on a trusted lab network (D-015).

## Installation steps

**Step 1. Install the prerequisites:** Python 3.10 or higher with venv, git, curl and
Node.js 20 or higher. Node.js is necessary only to build the UI. You can also build
`frontend/dist` on a different computer and copy it.

```sh
sudo apt update
sudo apt install -y python3 python3-venv git curl ca-certificates
# Node.js 22 LTS (on Ubuntu 22.04 and 24.04, the nodejs package of the distribution is too old)
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
```

**Step 2. Get the TRex Python client:** The GUI uses the Python client of the TRex release.
If TRex runs on this host, the release is already in `/opt/trex/v3.08` (refer to
[Install TRex](Install-TRex)): go to step 3. If not, download the release. Extract only the
client and the example profiles (`stl/`). The profile library of the GUI shows these profiles.

```sh
sudo mkdir -p /opt/trex && cd /opt/trex
sudo curl -fLO https://trex-tgn.cisco.com/trex/release/v3.08.tar.gz
sudo tar -xzf v3.08.tar.gz v3.08/automation/trex_control_plane/interactive v3.08/external_libs v3.08/stl
sudo rm v3.08.tar.gz
```

**Step 3. Make the service user and get the code:**

```sh
sudo useradd --system --home-dir /opt/trex-gui --shell /usr/sbin/nologin trex-gui
sudo mkdir -p /opt/trex-gui
sudo git clone https://github.com/eitelf/TRex-GUI.git /opt/trex-gui/src
```

**Step 4. Build the UI and install the GUI in a virtual environment:**

```sh
cd /opt/trex-gui/src/frontend
sudo npm ci && sudo npm run build
sudo python3 -m venv /opt/trex-gui/venv
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
```

**Step 5. Configure the GUI:** The defaults are port 80 on all interfaces, the TRex client in
`/opt/trex/v3.08`, and HTTP only. To change them, edit the file. For example, you can enable
HTTPS in this file. For all settings, refer to [Settings](#settings).

```sh
sudo install -d -m 755 /etc/trex-gui
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.env /etc/trex-gui/trex-gui.env
sudoedit /etc/trex-gui/trex-gui.env
```

**Step 6. Install and start the service:**

```sh
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now trex-gui
systemctl status trex-gui          # the status must be "active (running)"
journalctl -u trex-gui -f          # logs (they show the URL and the certificate data)
```

Open `http://<server>/` in a browser. If a firewall is active, open the ports:
`sudo ufw allow 80,443/tcp`. On RHEL, use
`sudo firewall-cmd --permanent --add-service={http,https} && sudo firewall-cmd --reload`.

The next step is [First steps](First-Steps).

## HTTPS on port 443

1. In `/etc/trex-gui/trex-gui.env`, set `TREX_GUI_HTTPS=1`.
2. Do `sudo systemctl restart trex-gui`.

The GUI then uses `https://<host>/`. It sends browsers from `http://<host>/` to this address.

If you do not set a certificate, the GUI makes a **self-signed certificate** in
`/var/lib/trex-gui/` at the first start. It uses this certificate again at each start. The
certificate is for localhost, 127.0.0.1, ::1 and the host name. To add more names, set
`TREX_GUI_TLS_SAN`. Browsers show a warning for this certificate one time.

To use your own certificate, also set `TREX_GUI_TLS_CERT` and `TREX_GUI_TLS_KEY`. Then give
the service permission to read the key:
`sudo chown root:trex-gui privkey.pem && sudo chmod 640 privkey.pem`.

## Settings

Set each setting in `/etc/trex-gui/trex-gui.env`, then do `sudo systemctl restart trex-gui`.
Each setting is also a command-line option of `trex-gui` (refer to `trex-gui --help`).

| Environment variable | Option | Default | Function |
|---|---|---|---|
| `TREX_GUI_HOST` | `--host` | `0.0.0.0` | The address that the GUI listens on. `127.0.0.1` = only this computer. `::` = IPv6. |
| `TREX_GUI_PORT` | `--port` | `80` | The HTTP port. With HTTPS, this port only sends browsers to HTTPS. `0` disables the port. |
| `TREX_GUI_HTTPS=1` | `--https` | off | Use HTTPS. |
| `TREX_GUI_HTTPS_PORT` | `--https-port` | `443` | The HTTPS port. |
| `TREX_GUI_TLS_CERT`, `TREX_GUI_TLS_KEY` | `--tls-cert`, `--tls-key` | self-signed | Your PEM certificate (chain) and key. These settings also set HTTPS. |
| `TREX_GUI_TLS_SAN` | `--tls-san` | host names | More names and IP addresses for the self-signed certificate. |
| `TREX_GUI_DATA_DIR` | `--data-dir` | `/var/lib/trex-gui` (service), `~/.local/share/trex-gui` (other) | The directory for the server database (`servers.json`), the reports, the time reference and the self-signed certificate. |
| `TREX_GUI_SEED_SERVERS` | `--seed-server` | — | `NAME=HOST[:RPC[:ASYNC]]`. The GUI adds this server if no server has this name. |
| `TREX_CLIENT_PATH` | `--client-path` | — | The TRex release directory (Python client). |
| `TREX_GUI_PROFILE_DIRS` | `--profile-dir` | — | More profile directories for the profile library. In the environment variable, put `:` or `;` between the directories. |
| `TREX_GUI_DEMO=1` | `--demo` | off | Use a simulated TRex. |

To show the NTP servers that DHCP gave to the GUI host in the *Time reference*, install the
helper `trex-host-netinfo` also on the GUI host, if it is not a TRex host
([Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper)).

The API documentation (Swagger UI) is at `http://<server>/api/docs`. In the GUI, click
**API docs** in the top bar (next to **Theme**).

## Update

```sh
cd /opt/trex-gui/src && sudo git pull
cd frontend && sudo npm ci && sudo npm run build
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
sudo systemctl restart trex-gui
```

> **NOTE:** A restart of the GUI closes the connections to the TRex servers. TRex continues
> to run. Connect again on the Server page.

If a host has the helper `trex-host-netinfo`, install the helper of the new version on that
host again ([Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper)).
The files are in `/opt/trex-gui/src/deploy/linux`. On the GUI server, if it is also the TRex
host:

```sh
sudo install -m 755 /opt/trex-gui/src/deploy/linux/trex-host-netinfo /usr/local/sbin/
```

## Run without systemd

For a quick test with your own user, do these steps:

1. Make a venv and install the GUI as in step 4.
2. Do `.venv/bin/trex-gui --port 8080 --client-path /opt/trex/v3.08`.

On Linux, only root can use ports 80 and 443. To use port 80, use the service or root.
Alternatively, give Python the permission:
`sudo setcap cap_net_bind_service=+ep "$(readlink -f .venv/bin/python)"`.

To try the GUI without TRex, do `.venv/bin/trex-gui --port 8080 --demo`.

## Uninstall

```sh
sudo systemctl disable --now trex-gui
sudo rm /etc/systemd/system/trex-gui.service && sudo systemctl daemon-reload
sudo rm -rf /opt/trex-gui /etc/trex-gui /var/lib/trex-gui && sudo userdel trex-gui
```
