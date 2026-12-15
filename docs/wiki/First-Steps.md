# First steps

Do these steps after you install TRex ([Install TRex](Install-TRex)) and the GUI server
([Install the GUI server](Install-GUI-Server)).

## Step 1. Add the TRex server

1. Open `http://<GUI server>/` and go to the **Server** page.
2. Click **Add server**. Type a name and the address of the TRex host. Keep the RPC port 4501 and the
   async port 4500.
3. Select *TRex daemon runs on this host*. Keep the daemon port 8090.
4. Save the entry.

The **TRex** column shows the state of TRex and the source of the TRex config. On a new
host, it shows *Stopped* and *No TRex config*.

## Step 2. Make the TRex config

1. Click **Set up TRex config**.
2. Select **Guided setup**. The GUI reads the network cards of the host and makes a first
   config.
3. Do the steps of the editor: *Interfaces*, *Addresses*, *CPU*, *More*, *Review*. Each step
   explains its settings.
4. Click **Save and start**.

For all the settings, refer to [User guide: TRex config](User-Guide#trex-config-trex_cfgyaml).

> **WARNING:** Do not select a card that the table marks *In use by Linux*. This card is
> usually the management connection.

## Step 3. Start TRex and connect

The GUI starts TRex in ASTF mode (*Save and start*, or **Start ASTF**) or in STL mode
(**Start STL**). Then it connects. The header shows the server and the mode.

## Step 4. Start traffic

1. Go to the **Traffic Profile** page.
2. Acquire the ports. On an ASTF server, click **Acquire all**.
3. Select a profile in the profile library, for example `stl/udp_1pkt_simple.py` (STL) or
   `astf/http_simple.py` (ASTF). Load it.
4. Start the traffic. The GUI sets the counters to zero and opens the **Telemetry** page. This
   page shows the rates and the counters.
5. To stop the traffic, click **Stop traffic** in the header.

## Step 5. Optional: see the neighbors

To see the switch or the DUT that is connected to a port, set the **Neighbor (LLDP/CDP)**
switch of the port to on. After approximately 30 s, the *Neighbors* table shows the device.
Refer to [User guide: port names and neighbors](User-Guide#port-names-and-neighbors-lldpcdp).

## Step 6. Optional: see the DHCP addresses of the host

If the helper `trex-host-netinfo` is on the TRex host
([Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper)), the
**Server** page shows the card *Host network (DHCP)*. It shows the IP address of each
interface and tells if TRex can send with the DHCP address of a test port. Refer to
[User guide: Host network (DHCP)](User-Guide#host-network-dhcp).
