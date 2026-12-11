import { ApiError } from "../api/client";

export interface Explained {
  title: string;
  hint: string;
  detail: string;
}

// Distinct, actionable messages per failure mode (issue #5).
const EXPLAIN: Partial<Record<ApiError["code"], { title: string; hint: string }>> = {
  connection_failed: {
    title: "Connection refused or host unreachable",
    hint: "Check the host name and RPC port, and that TRex is running in interactive mode (-i).",
  },
  client_not_found: {
    title: "TRex Python client not found",
    hint: "Set TREX_CLIENT_PATH (or --client-path) on the machine running trex-gui to a TRex release directory, then restart it.",
  },
  timeout: {
    title: "TRex did not respond in time",
    hint: "The host is reachable but the server did not answer. It may be starting up or overloaded; try again or raise the timeout.",
  },
  api_version_mismatch: {
    title: "Client/server API version mismatch",
    hint: "The TRex Python client used by the bridge (TREX_CLIENT_PATH) must come from the same TRex release as the server.",
  },
  not_connected: {
    title: "Not connected",
    hint: "Connect to a TRex server first.",
  },
  port_owned: {
    title: "Port owned by another user",
    hint: "Use Force acquire to take it over, if you are sure nobody else is using it.",
  },
  port_not_acquired: {
    title: "Port not acquired",
    hint: "Acquire the port before sending traffic commands.",
  },
  invalid_profile: {
    title: "Profile could not be loaded",
    hint: "The path is resolved on the machine running the bridge. Check the path and the profile's tunables.",
  },
  invalid_state: {
    title: "Not possible in the current port state",
    hint: "Refresh the ports view and check the port state.",
  },
  network_error: {
    title: "Bridge not reachable",
    hint: "Is the trex-gui process still running?",
  },
  unauthorized: {
    title: "Unauthorized",
    hint: "The bridge requires an API token.",
  },
  report_not_found: {
    title: "Report not found",
    hint: "It may have been deleted; reload the Reports page.",
  },
  daemon_unreachable: {
    title: "TRex daemon not reachable",
    hint: "Start trex_daemon_server on the TRex host (wiki: Install TRex) and check the daemon port in the server entry.",
  },
  daemon_error: {
    title: "The TRex daemon reported an error",
    hint: "Open the TRex log for details (e.g. a wrong config file or not enough hugepages).",
  },
  trex_config_missing: {
    title: "No TRex config on the host",
    hint: "TRex needs a platform config (trex_cfg.yaml) with its ports. Make one with TRex config → guided setup; the GUI then uses it for every start.",
  },
  invalid_trex_config: {
    title: "TRex config not valid",
    hint: "Correct the named setting. Nothing was saved.",
  },
  server_mode: {
    title: "Server runs another TRex mode",
    hint: "This GUI supports Stateless (STL) and Advanced Stateful (ASTF) servers; the bridge picks the mode on connect.",
  },
  invalid_port_group: {
    title: "Invalid port group",
    hint: "Every group needs a unique name and two different ports that exist; a port can be in one group only.",
  },
  invalid_import: {
    title: "Server list not imported",
    hint: "Use a YAML or JSON file exported by a TRex GUI (or a list of entries with name and host). Nothing was changed.",
  },
  validation_error: {
    title: "Invalid input",
    hint: "Check the form values.",
  },
};

export function explainError(err: unknown): Explained {
  if (err instanceof ApiError) {
    const e = EXPLAIN[err.code] ?? { title: "TRex error", hint: "" };
    return { ...e, detail: err.message };
  }
  return { title: "Unexpected error", hint: "", detail: String(err) };
}
