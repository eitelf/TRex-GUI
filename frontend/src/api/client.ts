// Thin typed client for the local bridge API. The UI never talks to TRex directly (D-002).
// Since #18 every TRex call is scoped to a saved server: /api/servers/{id}/...
import type {
  RecordingStatus,
  ReportInfo,
  DaemonStatus,
  TrexMode,
  AstfStartRequest,
  AstfStats,
  ErrorCode,
  HostTrexConfig,
  HostNetworkView,
  DhcpNtpServer,
  ImportResult,
  NicInfo,
  TrexConfig,
  TrexConfigCheck,
  TimeRefInfo,
  TimeRefSettings,
  PgidStats,
  PortGroup,
  PortInfo,
  PortSettings,
  ProfileCatalog,
  ProfileRequest,
  ServerEntryIn,
  ServerInfo,
  ServerState,
  StartRequest,
  StatsSnapshot,
  TrexEvent,
} from "./types";

export class ApiError extends Error {
  readonly code: ErrorCode;
  readonly status: number;

  constructor(code: ErrorCode, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    // a Blob (e.g. a picked file) goes as it is; anything else as JSON
    const raw = body instanceof Blob;
    res = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || raw ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    });
  } catch (e) {
    throw new ApiError("network_error", `Bridge not reachable: ${(e as Error).message}`, 0);
  }
  if (res.status === 204) return undefined as T;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const d = (data ?? {}) as { code?: ErrorCode; message?: string; detail?: unknown };
    if (res.status === 422 && d.detail !== undefined) {
      const first = Array.isArray(d.detail)
        ? (d.detail[0] as { loc?: unknown[]; msg?: string })
        : null;
      const where = first?.loc ? String(first.loc[first.loc.length - 1]) : "";
      throw new ApiError(
        "validation_error",
        first?.msg ? `${where ? `${where}: ` : ""}${first.msg}` : "Invalid input",
        res.status,
      );
    }
    throw new ApiError(d.code ?? "trex_error", d.message ?? res.statusText, res.status);
  }
  return data as T;
}

const post = <T = void>(path: string, body: unknown = {}) => request<T>("POST", path, body);

/** Calls for one TRex server from the server database. */
export function serverApi(id: string) {
  const b = `/servers/${encodeURIComponent(id)}`;
  return {
    connect: () => post<ServerInfo>(`${b}/connect`),
    // TRex daemon (#30): TRex itself may be down
    daemonStatus: () => request<DaemonStatus>("GET", `${b}/daemon`),
    daemonStart: (mode?: TrexMode, connect = true) =>
      post<ServerState>(`${b}/daemon/start`, { mode: mode ?? null, connect }),
    daemonStop: () => post<ServerState>(`${b}/daemon/stop`),
    // stop and start again, e.g. to apply a changed TRex config (#51)
    daemonRestart: (mode?: TrexMode, connect = true) =>
      post<ServerState>(`${b}/daemon/restart`, { mode: mode ?? null, connect }),
    daemonLog: () => request<{ log: string }>("GET", `${b}/daemon/log`),
    // TRex platform config (#41): the host's NICs and file; the GUI's own config
    nics: () => request<NicInfo[]>("GET", `${b}/trex-config/devices`),
    hostConfig: () => request<HostTrexConfig>("GET", `${b}/trex-config/host`),
    setTrexConfig: (config: TrexConfig | null) =>
      request<ServerState>("PUT", `${b}/trex-config`, { config }),
    // test recording (#31): sampled on the GUI server until stop, then a PDF report
    recordingStart: (title: string, note = "", traffic = true) =>
      post<RecordingStatus>(`${b}/recording`, { title, note, traffic }),
    recordingStop: () => post<ReportInfo>(`${b}/recording/stop`),
    disconnect: () => post(`${b}/disconnect`),

    ports: () => request<PortInfo[]>("GET", `${b}/ports`),
    acquire: (ports: number[], force = false) => post(`${b}/ports/acquire`, { ports, force }),
    release: (ports: number[]) => post(`${b}/ports/release`, { ports }),
    reset: (ports: number[]) => post(`${b}/ports/reset`, { ports }),
    serviceMode: (ports: number[], enabled: boolean) =>
      post(`${b}/ports/service-mode`, { ports, enabled }),
    // host network from DHCP (#50): IPs per interface; a port can send with the host's IP
    hostNetwork: () => request<HostNetworkView>("GET", `${b}/host-network`),
    setPortIpv4: (port: number, src_ipv4: string, dst_ipv4: string) =>
      post(`${b}/ports/ipv4`, { port, src_ipv4, dst_ipv4 }),

    loadProfile: (req: ProfileRequest) => post(`${b}/traffic/profile`, req),
    removeStreams: (ports: number[]) => post(`${b}/traffic/remove-streams`, { ports }),
    start: (req: StartRequest) => post(`${b}/traffic/start`, req),
    stop: (ports: number[], force = false) => post(`${b}/traffic/stop`, { ports, force }),
    pause: (ports: number[]) => post(`${b}/traffic/pause`, { ports }),
    resume: (ports: number[]) => post(`${b}/traffic/resume`, { ports }),
    update: (ports: number[], mult: string, force = false) =>
      post(`${b}/traffic/update`, { ports, mult, force }),

    stats: () => request<StatsSnapshot>("GET", `${b}/stats`),
    // ASTF (#8): one profile for the whole server; load/stop/update use /traffic/*
    astfStart: (req: AstfStartRequest) => post(`${b}/astf/start`, req),
    astfStats: () => request<AstfStats>("GET", `${b}/astf/stats`),
    pgidStats: () => request<PgidStats>("GET", `${b}/stats/pgids`),
    clearStats: (ports?: number[]) => post(`${b}/stats/clear`, { ports: ports ?? null }),
  };
}

export type ServerApi = ReturnType<typeof serverApi>;

export const api = {
  servers: () => request<ServerState[]>("GET", "/servers"),
  createServer: (entry: ServerEntryIn) => post<ServerState>("/servers", entry),
  // server list as a file (#35): YAML or JSON out, either in (merged by name)
  serversExportUrl: (format: "yaml" | "json") => `/api/servers/export?format=${format}`,
  // time reference for logs and reports (#39)
  timeRef: () => request<TimeRefInfo>("GET", "/timeref"),
  setTimeRef: (s: TimeRefSettings) => request<TimeRefInfo>("PUT", "/timeref", s),
  checkTimeRef: () => post<TimeRefInfo>("/timeref/check"),
  // NTP servers that DHCP gave to the GUI host and the TRex hosts (#49)
  timeRefDhcpNtp: () => request<DhcpNtpServer[]>("GET", "/timeref/dhcp-ntp"),
  // TRex platform config (#41): check a config and make its YAML; read a YAML file
  checkTrexConfig: (config: TrexConfig) =>
    post<TrexConfigCheck>("/trex-config/check", { config }),
  parseTrexConfig: (file: Blob) => post<TrexConfigCheck>("/trex-config/parse", file),
  importServers: (file: Blob) => post<ImportResult>("/servers/import", file),
  updateServer: (id: string, entry: ServerEntryIn) =>
    request<ServerState>("PUT", `/servers/${encodeURIComponent(id)}`, entry),
  deleteServer: (id: string) => request<void>("DELETE", `/servers/${encodeURIComponent(id)}`),
  /** groups = null resets to TRex's default pairs (#21) */
  setPortGroups: (id: string, groups: PortGroup[] | null) =>
    request<ServerState>("PUT", `/servers/${encodeURIComponent(id)}/port-groups`, { groups }),
  /** Name a port or switch LLDP/CDP on it (#25, #26); only the given fields change. */
  setPortSettings: (id: string, port: number, changes: Partial<PortSettings>) =>
    request<ServerState>(
      "PUT",
      `/servers/${encodeURIComponent(id)}/ports/${port}/settings`,
      changes,
    ),
  server: serverApi,

  profiles: () => request<ProfileCatalog>("GET", "/profiles"),
  reports: () => request<ReportInfo[]>("GET", "/reports"),
  deleteReport: (id: string) =>
    request<void>("DELETE", `/reports/${encodeURIComponent(id)}`),
  reportPdfUrl: (id: string) => `/api/reports/${encodeURIComponent(id)}/pdf`,
  events: () => request<TrexEvent[]>("GET", "/events"),
  clearEvents: () => post("/events/clear"),
};
