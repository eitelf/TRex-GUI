// TRex platform config (trex_cfg.yaml) in the guided editor (#41): the editor works on a
// "draft" (one row per port, plain strings for inputs); the bridge checks the config and makes
// the YAML. Keys the editor does not know stay in `extra` and go back unchanged.
import type { NicInfo, TrexConfig, TrexPlatform, TrexPortInfo } from "../api/types";

export type IfaceKind = "pci" | "linux" | "dummy" | "custom";
export type AddrMode = "ip" | "mac" | "none";

export interface PortDraft {
  kind: IfaceKind;
  /** pci: PCI address; linux: Linux interface name; custom: the whole interface string */
  value: string;
  addr: AddrMode;
  ip: string;
  gw: string;
  src_mac: string;
  dest_mac: string;
  /** other port_info keys (e.g. vlan) */
  extra: Record<string, unknown>;
}

export interface DualIfDraft {
  socket: number;
  threads: string; // "2,3"
}

export interface ConfigDraft {
  ports: PortDraft[];
  c: number | null;
  low_end: boolean;
  platformAuto: boolean;
  master: number;
  latency: number;
  dualIf: DualIfDraft[];
  platformExtra: Record<string, unknown>;
  prefix: string;
  limit_memory: number | null;
  port_bandwidth_gb: number | null;
  /** other top-level keys (port_limit, memory, rx_desc, ...) */
  extra: Record<string, unknown>;
}

export interface EntryPorts {
  rpc: number;
  pub: number;
}

const DEFAULT_RPC = 4501;
const DEFAULT_PUB = 4500;
const KNOWN = new Set([
  "version",
  "interfaces",
  "port_info",
  "c",
  "low_end",
  "platform",
  "prefix",
  "limit_memory",
  "port_bandwidth_gb",
  "zmq_rpc_port",
  "zmq_pub_port",
]);
const PCI = /^([0-9A-Fa-f]{4}:)?[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}\.[0-7](\/\d+)?$/;
const AF_PACKET = /^--vdev=net_af_packet\d+,iface=([A-Za-z0-9_.@:-]+)$/;

export function emptyPort(kind: IfaceKind = "pci", value = ""): PortDraft {
  return { kind, value, addr: "none", ip: "", gw: "", src_mac: "", dest_mac: "", extra: {} };
}

export function parseInterface(iface: string): Pick<PortDraft, "kind" | "value"> {
  if (iface === "dummy") return { kind: "dummy", value: "" };
  const af = AF_PACKET.exec(iface);
  if (af) return { kind: "linux", value: af[1] };
  if (PCI.test(iface)) return { kind: "pci", value: iface };
  return { kind: "custom", value: iface };
}

/** The PCI address as TRex users write it: "82:00.0" (the domain only when not 0000). */
export function shortPci(pci: string): string {
  return pci.startsWith("0000:") ? pci.slice(5) : pci;
}

function omit<T extends object>(o: T, keys: Iterable<string>): Record<string, unknown> {
  const skip = new Set(keys);
  return Object.fromEntries(Object.entries(o).filter(([k]) => !skip.has(k)));
}

export function toDraft(cfg: TrexConfig): ConfigDraft {
  const ports = cfg.interfaces.map((iface, i) => {
    const p: PortDraft = { ...emptyPort(), ...parseInterface(iface) };
    const info: TrexPortInfo | undefined = cfg.port_info?.[i];
    if (info) {
      p.extra = omit(info, ["ip", "default_gw", "src_mac", "dest_mac"]);
      p.ip = info.ip ?? "";
      p.gw = info.default_gw ?? "";
      p.src_mac = info.src_mac ?? "";
      p.dest_mac = info.dest_mac ?? "";
      p.addr = info.ip ? "ip" : info.dest_mac || info.src_mac ? "mac" : "none";
    }
    return p;
  });
  const pf = cfg.platform ?? null;
  return {
    ports,
    c: cfg.c ?? null,
    low_end: !!cfg.low_end,
    platformAuto: !pf,
    master: pf?.master_thread_id ?? 0,
    latency: pf?.latency_thread_id ?? 1,
    dualIf: pf
      ? pf.dual_if.map((d) => ({ socket: d.socket, threads: d.threads.join(",") }))
      : [],
    platformExtra: pf ? omit(pf, ["master_thread_id", "latency_thread_id", "dual_if"]) : {},
    prefix: cfg.prefix ?? "",
    limit_memory: cfg.limit_memory ?? null,
    port_bandwidth_gb: cfg.port_bandwidth_gb ?? null,
    extra: omit(cfg, KNOWN),
  };
}

export function interfaceString(p: PortDraft, linuxIndex: number): string {
  switch (p.kind) {
    case "dummy":
      return "dummy";
    case "linux":
      return `--vdev=net_af_packet${linuxIndex},iface=${p.value.trim()}`;
    case "pci":
      return shortPci(p.value.trim());
    default:
      return p.value.trim();
  }
}

export function parseThreads(text: string): number[] {
  return text
    .split(/[\s,]+/)
    .filter(Boolean)
    .map(Number);
}

/** The config the editor sends to the bridge. The ZMQ ports follow the server entry. */
export function fromDraft(d: ConfigDraft, entry: EntryPorts): TrexConfig {
  let linux = 0;
  const interfaces = d.ports.map((p) => interfaceString(p, p.kind === "linux" ? linux++ : 0));
  const cfg: TrexConfig = { version: 2, interfaces };
  if (d.c) cfg.c = d.c;
  if (d.low_end) cfg.low_end = true;
  if (d.prefix.trim()) cfg.prefix = d.prefix.trim();
  if (d.limit_memory) cfg.limit_memory = d.limit_memory;
  if (d.port_bandwidth_gb) cfg.port_bandwidth_gb = d.port_bandwidth_gb;
  if (entry.pub !== DEFAULT_PUB) cfg.zmq_pub_port = entry.pub;
  if (entry.rpc !== DEFAULT_RPC) cfg.zmq_rpc_port = entry.rpc;
  if (d.ports.some((p) => p.addr !== "none" || Object.keys(p.extra).length)) {
    cfg.port_info = d.ports.map((p) => {
      const info: TrexPortInfo = { ...p.extra };
      if (p.addr === "ip") {
        info.ip = p.ip.trim();
        info.default_gw = p.gw.trim();
      } else if (p.addr === "mac") {
        if (p.src_mac.trim()) info.src_mac = p.src_mac.trim();
        info.dest_mac = p.dest_mac.trim();
      }
      return info;
    });
  }
  if (!d.platformAuto) {
    const platform: TrexPlatform = {
      ...d.platformExtra,
      master_thread_id: d.master,
      latency_thread_id: d.latency,
      dual_if: d.dualIf.map((x) => ({ socket: x.socket, threads: parseThreads(x.threads) })),
    };
    cfg.platform = platform;
  }
  return { ...cfg, ...d.extra };
}

/** Port 0 <-> port 1 cabled together (or through a switch): each pair points at each other. */
export function loopbackAddresses(ports: PortDraft[]): PortDraft[] {
  const ip = (i: number) => {
    const n = (i % 254) + 1;
    return `${n}.${n}.${n}.${n}`;
  };
  return ports.map((p, i) => {
    const partner = i % 2 === 0 ? i + 1 : i - 1;
    // a dummy has no addresses, and its partner has no loopback peer: the user sets the DUT
    if (p.kind === "dummy" || ports[partner]?.kind === "dummy")
      return { ...p, addr: "none" as AddrMode };
    return { ...p, addr: "ip" as AddrMode, ip: ip(i), gw: ip(partner) };
  });
}

/** The NICs TRex can take: not used by Linux now (management). */
export function freeNics(nics: NicInfo[]): NicInfo[] {
  return nics.filter((n) => !n.active);
}

/** A first draft from the host's NICs: every free NIC is a port, through DPDK when the driver is
 *  known to work, else through its Linux interface. An odd count gets a dummy port. */
export function guidedDraft(nics: NicInfo[]): ConfigDraft {
  const ports = freeNics(nics).map((n) =>
    n.dpdk_supported || !n.interface ? emptyPort("pci", shortPci(n.pci)) : emptyPort("linux", n.interface),
  );
  while (ports.length < 2) ports.push(emptyPort("linux", ""));
  if (ports.length % 2) ports.push(emptyPort("dummy"));
  return {
    ports: loopbackAddresses(ports),
    c: 1,
    low_end: false,
    platformAuto: true,
    master: 0,
    latency: 1,
    dualIf: [],
    platformExtra: {},
    prefix: "",
    limit_memory: null,
    port_bandwidth_gb: null,
    extra: {},
  };
}

export function nicFor(p: PortDraft, nics: NicInfo[]): NicInfo | undefined {
  if (p.kind === "pci") return nics.find((n) => shortPci(n.pci) === shortPci(p.value.trim()));
  if (p.kind === "linux") return nics.find((n) => n.interface === p.value.trim());
  return undefined;
}

export interface Problem {
  level: "error" | "warning";
  text: string;
}

/** What the editor shows at once, before the bridge checks the whole config. */
export function draftProblems(d: ConfigDraft, nics: NicInfo[]): Problem[] {
  const out: Problem[] = [];
  const n = d.ports.length;
  if (n < 2) out.push({ level: "error", text: "TRex needs at least 2 ports." });
  if (n % 2)
    out.push({
      level: "error",
      text: `TRex needs an even number of ports (${n} now). Add a port of the type dummy.`,
    });
  const seen = new Map<string, number>();
  d.ports.forEach((p, i) => {
    if (p.kind !== "dummy" && !p.value.trim())
      out.push({ level: "error", text: `Port ${i}: select or type the interface.` });
    const key = `${p.kind === "pci" ? shortPci(p.value.trim()) : p.value.trim()}`;
    if (p.kind !== "dummy" && key) {
      if (seen.has(key))
        out.push({ level: "error", text: `Port ${i}: ${key} is also port ${seen.get(key)}.` });
      else seen.set(key, i);
    }
    const nic = nicFor(p, nics);
    if (nic?.active)
      out.push({
        level: "warning",
        text: `Port ${i}: ${nic.interface ?? nic.pci} is in use by Linux (for example the management connection). TRex takes it away from Linux.`,
      });
    if (p.kind === "pci" && nic && nic.dpdk_supported === null)
      out.push({
        level: "warning",
        text: `Port ${i}: DPDK may not support the driver ${nic.driver ?? "?"}. If TRex does not start, use the type "Linux interface".`,
      });
  });
  for (let i = 0; i + 1 < n; i += 2) {
    const a = nicFor(d.ports[i], nics)?.numa;
    const b = nicFor(d.ports[i + 1], nics)?.numa;
    if (a != null && b != null && a !== b)
      out.push({
        level: "warning",
        text: `Ports ${i} and ${i + 1} are on different CPU sockets (NUMA ${a} and ${b}). The pair is slower than two ports on the same socket.`,
      });
  }
  d.ports.forEach((p, i) => {
    if (p.addr === "ip" && (!p.ip.trim() || !p.gw.trim()))
      out.push({ level: "error", text: `Port ${i}: type the IP address and the gateway.` });
    if (p.addr === "mac" && !p.dest_mac.trim())
      out.push({ level: "error", text: `Port ${i}: type the destination MAC address.` });
  });
  if (!d.platformAuto && d.dualIf.length < Math.floor(n / 2))
    out.push({
      level: "error",
      text: `Give the cores for each of the ${Math.floor(n / 2)} port pairs, or let TRex select the cores.`,
    });
  return out;
}

/** Make the manual platform rows fit the number of port pairs. */
export function fitDualIf(d: ConfigDraft, nics: NicInfo[]): DualIfDraft[] {
  const pairs = Math.floor(d.ports.length / 2);
  const rows = d.dualIf.slice(0, pairs);
  let next = Math.max(d.master, d.latency, ...rows.flatMap((r) => parseThreads(r.threads))) + 1;
  while (rows.length < pairs) {
    const socket = nicFor(d.ports[rows.length * 2], nics)?.numa ?? 0;
    const per = Math.max(1, d.c ?? 1);
    rows.push({
      socket,
      threads: Array.from({ length: per }, (_, k) => next + k).join(","),
    });
    next += per;
  }
  return rows;
}

// --- explanations (#41): one text per setting ------------------------------------------------
export const HELP = {
  intro:
    "TRex reads its ports, addresses and CPU cores from a platform config file (trex_cfg.yaml) on the TRex host. Without this file TRex does not start. The GUI keeps the config for this server and sends it to the host with each start, so you do not have to log in to the host.",
  sourceGuided:
    "The GUI reads the network cards of the host and makes a first config. You check and change each step.",
  sourceHost: "Use the file that is on the host now (/etc/trex_cfg.yaml) as the start point.",
  sourceFile: "Read a trex_cfg.yaml file from your computer, for example an export.",
  sourceRemove:
    "Delete the config in the GUI. TRex then uses the config file of the host again (if there is one).",
  interfaces:
    "Each row is a TRex port. The order sets the port number: the first row is port 0. TRex uses the ports in pairs (0 and 1, 2 and 3, ...), so the number of ports must be even.",
  kindPci:
    "NIC (DPDK): TRex takes the card from Linux and uses it directly. This gives the full rate. Use it for cards that DPDK supports (Intel, Mellanox/NVIDIA, Broadcom and more).",
  kindLinux:
    "Linux interface (af_packet): TRex sends and receives through the Linux kernel. It works with all cards and with virtual interfaces (veth, bridges), but the rate is much lower.",
  kindDummy:
    "Dummy: a port without a card. Use it to make the number of ports even.",
  kindCustom:
    "Custom: any interface string that TRex accepts, for example --vdev=net_tap0.",
  activeNic:
    "In use by Linux: this card has an active connection, for example to the management network. Do not select it, or you lose that connection.",
  addresses:
    "TRex must know where to send packets. With IP and gateway, TRex finds the MAC address of the gateway with ARP. With MAC addresses, TRex sends to a fixed destination MAC.",
  addrIp:
    "IP + gateway: the IPv4 address of this TRex port and the address of the next device (the device under test, or the other TRex port in a loopback).",
  addrMac:
    "MAC: the destination MAC address (and optionally the source MAC) of this port. Use it for a layer 2 device under test.",
  addrNone: "TRex default: TRex uses its default MAC addresses. Use it only for simple tests.",
  loopback:
    "Loopback: port 0 is cabled to port 1 (directly or through a switch). The pair gets the addresses 1.1.1.1 and 2.2.2.2, and each port uses the other one as gateway.",
  cores:
    "Cores per port pair (c): the number of CPU threads that send and receive for each pair. More cores give a higher rate. Start with 1. For Linux interfaces, 1 is enough.",
  lowEnd:
    "Low end: all TRex threads run on one core with less memory. Use it on small hosts and in virtual machines. TRex then ignores the core selection below.",
  platform:
    "Core selection: TRex can select the CPU threads itself. Select them manually only when you must keep TRex away from other work on the host.",
  master: "Master thread: the thread for control and statistics.",
  latency: "Latency thread: the thread for latency measurement packets.",
  dualIf:
    "Each port pair: the CPU socket (NUMA node) of its cards and the threads for its traffic. Use threads on the same socket as the cards.",
  prefix:
    "Prefix: a name for this TRex instance. Necessary only when two TRex instances run on the same host.",
  limitMemory:
    "Memory limit (MB): the most hugepage memory that TRex takes. Leave empty for the TRex default.",
  bandwidth:
    "Port bandwidth (Gb/s): the speed TRex assumes for memory sizing. Leave empty to let TRex use the link speed.",
  zmq:
    "RPC and async ports: TRex opens the ports of the server entry. The GUI sets them in the config automatically.",
  review:
    "This is the file that TRex gets. Check the warnings. You can edit the YAML directly, for example to add settings that the steps do not show.",
  extra: "More settings from the imported file. The GUI keeps them as they are.",
} as const;
