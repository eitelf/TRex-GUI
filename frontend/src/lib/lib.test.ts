import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import { reduceLive, wsUrl, type LiveState } from "../api/live";
import { port } from "../test/fakeBridge";
import { explainError } from "./errors";
import { formatRate, formatSpeed } from "./format";
import { allowed } from "./portRules";
import { parseTunables, TunablesError } from "./tunables";

describe("parseTunables", () => {
  it("parses lines and commas, coerces numbers/booleans, strips leading --", () => {
    expect(parseTunables("pps=1000, --size=64\nflag=true\nname=abc\n# c\n")).toEqual({
      pps: 1000,
      size: 64,
      flag: true,
      name: "abc",
    });
  });
  it("rejects malformed entries", () => {
    expect(() => parseTunables("novalue")).toThrow(TunablesError);
    expect(() => parseTunables("bad key=1")).toThrow(TunablesError);
  });
  it("empty input is no tunables", () => expect(parseTunables("  \n")).toEqual({}));
});

describe("portRules", () => {
  const mine = (over = {}) => port(0, { acquired: true, owner: "me", ...over });
  it("nothing is allowed without a selection", () => {
    expect(allowed("start", [])).toBe(false);
    expect(allowed("acquire", [])).toBe(false);
  });
  it("traffic needs acquired ports; acquire needs unacquired ones", () => {
    expect(allowed("start", [port(0, { stream_count: 1 })])).toBe(false);
    expect(allowed("acquire", [port(0)])).toBe(true);
    expect(allowed("acquire", [mine()])).toBe(false);
  });
  it("start needs streams, and force to restart active ports", () => {
    expect(allowed("start", [mine()])).toBe(false);
    expect(allowed("start", [mine({ stream_count: 1, state: "streams" })])).toBe(true);
    expect(allowed("start", [mine({ stream_count: 1, state: "transmitting" })])).toBe(false);
    expect(allowed("start", [mine({ stream_count: 1, state: "transmitting" })], true)).toBe(true);
  });
  it("state-dependent actions", () => {
    const tx = [mine({ state: "transmitting", stream_count: 1 })];
    const paused = [mine({ state: "paused", stream_count: 1 })];
    expect(allowed("pause", tx)).toBe(true);
    expect(allowed("resume", tx)).toBe(false);
    expect(allowed("resume", paused)).toBe(true);
    expect(allowed("update", paused)).toBe(true);
    expect(allowed("release", tx)).toBe(false);
    expect(allowed("loadProfile", tx)).toBe(false);
    expect(allowed("stop", [mine()])).toBe(false);
  });
});

describe("errors", () => {
  it("distinct titles for connection failure modes", () => {
    const t = (c: ApiError["code"]) => explainError(new ApiError(c, "x", 502)).title;
    const titles = new Set([t("connection_failed"), t("timeout"), t("api_version_mismatch")]);
    expect(titles.size).toBe(3);
  });
});

describe("live", () => {
  it("builds ws/wss URLs from the page location", () => {
    expect(wsUrl({ protocol: "http:", host: "127.0.0.1:8765" } as Location)).toBe(
      "ws://127.0.0.1:8765/api/ws",
    );
    expect(wsUrl({ protocol: "https:", host: "gui" } as Location)).toBe("wss://gui/api/ws");
  });
  it("reduces messages and caps the event history", () => {
    let s: LiveState = { online: true, ports: null, portsAt: 0, stats: null, events: [] };
    s = reduceLive(s, { type: "ports", data: [port(3)] });
    expect(s.ports?.[0].port_id).toBe(3);
    const ev = { timestamp: 1, severity: "info" as const, source: "server", message: "m" };
    s = reduceLive(s, { type: "events", data: Array(600).fill(ev) });
    expect(s.events).toHaveLength(500);
  });
});

describe("format", () => {
  it("formats rates and speeds", () => {
    expect(formatRate(1500, "pps")).toBe("1.50 kpps");
    expect(formatRate(12, "bps")).toBe("12 bps");
    expect(formatSpeed(10)).toBe("10 Gb/s");
    expect(formatSpeed(null)).toBe("—");
  });
});
