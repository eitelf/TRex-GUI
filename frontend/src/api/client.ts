// Thin typed client for the local bridge API. The UI never talks to TRex directly (D-002).
import type {
  ConnectionConfig,
  ErrorCode,
  ProfileCatalog,
  PgidStats,
  PortInfo,
  ProfileRequest,
  ServerInfo,
  SessionState,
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

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (e) {
    throw new ApiError("network_error", `Bridge not reachable: ${(e as Error).message}`, 0);
  }
  if (res.status === 204) return undefined as T;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const d = (data ?? {}) as { code?: ErrorCode; message?: string; detail?: unknown };
    if (res.status === 422 && d.detail !== undefined) {
      throw new ApiError("validation_error", "Invalid input", res.status);
    }
    throw new ApiError(d.code ?? "trex_error", d.message ?? res.statusText, res.status);
  }
  return data as T;
}

const post = <T = void>(path: string, body: unknown = {}) => request<T>("POST", path, body);

export const api = {
  session: () => request<SessionState>("GET", "/session"),
  connect: (cfg: ConnectionConfig) => post<ServerInfo>("/session/connect", cfg),
  disconnect: () => post("/session/disconnect"),

  ports: () => request<PortInfo[]>("GET", "/ports"),
  acquire: (ports: number[], force = false) => post("/ports/acquire", { ports, force }),
  release: (ports: number[]) => post("/ports/release", { ports }),
  reset: (ports: number[]) => post("/ports/reset", { ports }),
  serviceMode: (ports: number[], enabled: boolean) =>
    post("/ports/service-mode", { ports, enabled }),

  loadProfile: (req: ProfileRequest) => post("/traffic/profile", req),
  removeStreams: (ports: number[]) => post("/traffic/remove-streams", { ports }),
  start: (req: StartRequest) => post("/traffic/start", req),
  stop: (ports: number[], force = false) => post("/traffic/stop", { ports, force }),
  pause: (ports: number[]) => post("/traffic/pause", { ports }),
  resume: (ports: number[]) => post("/traffic/resume", { ports }),
  update: (ports: number[], mult: string, force = false) =>
    post("/traffic/update", { ports, mult, force }),

  stats: () => request<StatsSnapshot>("GET", "/stats"),
  clearStats: (ports?: number[]) => post("/stats/clear", { ports: ports ?? null }),
  events: () => request<TrexEvent[]>("GET", "/events"),
  clearEvents: () => post("/events/clear"),
  pgidStats: () => request<PgidStats>("GET", "/stats/pgids"),
  profiles: () => request<ProfileCatalog>("GET", "/profiles"),
};

export type Api = typeof api;
