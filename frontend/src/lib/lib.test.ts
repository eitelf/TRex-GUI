import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import { EMPTY_LIVE, reduceLive, wsUrl, type LiveState } from "../api/live";
import { port, serverState } from "../test/fakeBridge";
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
    let s: LiveState = { ...EMPTY_LIVE, online: true };
    s = reduceLive(s, { type: "ports", server: "a", data: [port(3)] });
    s = reduceLive(s, { type: "ports", server: "b", data: [port(4)] });
    expect(s.byServer.a.ports?.[0].port_id).toBe(3);
    expect(s.byServer.b.ports?.[0].port_id).toBe(4);
    // a server list without "b" connected forgets b's live data
    s = reduceLive(s, {
      type: "servers",
      data: [{ ...serverState({ id: "a", connected: true }) }, serverState({ id: "b" })],
    });
    expect(Object.keys(s.byServer)).toEqual(["a"]);
    const ev = { timestamp: 1, severity: "info" as const, source: "server", message: "m", seq: 1, server: null };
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

describe("telemetry helpers", () => {
  it("niceMax rounds up to 1/2/2.5/5/10 steps", async () => {
    const { niceMax } = await import("../components/LineChart");
    expect(niceMax(0)).toBe(1);
    expect(niceMax(7)).toBe(10);
    expect(niceMax(1800)).toBe(2000);
    expect(niceMax(2300)).toBe(2500);
    expect(niceMax(42_000_000)).toBe(50_000_000);
  });
  it("txRxSamples / perPortSamples pick scope and measure", async () => {
    const { txRxSamples, perPortSamples, portSeries } = await import(
      "../components/TelemetryPanel"
    );
    const { snapshot } = await import("../test/fakeBridge");
    const h = [snapshot(1, 10), snapshot(2, 20)];
    expect(txRxSamples(h, "total", "bps_l1").map((x) => x.values.tx)).toEqual([6720, 13440]);
    expect(txRxSamples(h, "total", "bps_l2")[1].values.rx).toBe(10240);
    expect(txRxSamples(h, "1", "pps")[1].values).toEqual({ tx: 0, rx: 20 });
    expect(txRxSamples(h, "9", "pps")).toEqual([]);
    const pp = perPortSamples(h, portSeries(["0", "1"]), "pps");
    expect(pp.tx[1].values).toEqual({ p0: 20, p1: 0 });
    expect(pp.rx[1].values).toEqual({ p0: 0, p1: 20 });
  });
  it("portSeries: fixed colour order by port, more than 8 ports fold into Other", async () => {
    const { portSeries, portColor, OTHER_KEY } = await import("../components/TelemetryPanel");
    expect(portSeries(["1", "0"]).map((x) => [x.key, x.color])).toEqual([
      ["p0", "var(--series-1)"],
      ["p1", "var(--series-2)"],
    ]);
    const ten = Array.from({ length: 10 }, (_, i) => String(i));
    const series = portSeries(ten);
    expect(series).toHaveLength(8);
    expect(series[6]).toMatchObject({ key: "p6", color: "var(--series-7)" });
    expect(series[7]).toMatchObject({
      key: OTHER_KEY,
      label: "Other ports (3)",
      color: "var(--series-other)",
    });
    expect(portColor(ten, "9")).toBe("var(--series-other)");
  });
  it("formats counts and microseconds", async () => {
    const { formatCount, formatUsec } = await import("./format");
    expect(formatCount(2023)).toBe("2,023");
    expect(formatCount(1_234_567)).toBe("1,234,567");
    expect(formatUsec(37)).toBe("37 µs");
    expect(formatUsec(9285)).toBe("9.29 ms");
    expect(formatUsec(1.25)).toBe("1.3 µs");
  });
});

describe("mergeEvents", () => {
  it("dedupes by seq, keeps local events, hides cleared, sorts by time", async () => {
    const { mergeEvents } = await import("./events");
    const { event } = await import("../test/fakeBridge");
    const local = { ...event(0), seq: -1, source: "ui", timestamp: 1_700_000_002.5 };
    const out = mergeEvents([event(1), event(2)], [event(2), event(3)], [local], 1);
    expect(out.map((e) => e.seq)).toEqual([2, -1, 3]);
  });
});

describe("axis format", () => {
  it("trims trailing zeros", async () => {
    const { formatRateShort } = await import("./format");
    expect(formatRateShort(500_000, "bps")).toBe("500 kbps");
    expect(formatRateShort(1_250_000, "bps")).toBe("1.25 Mbps");
    expect(formatRateShort(0, "pps")).toBe("0 pps");
    expect(formatRateShort(100, "pps")).toBe("100 pps");
    expect(formatRateShort(2_000, "pps")).toBe("2 kpps");
    expect(formatRateShort(2_500, "pps")).toBe("2.5 kpps");
  });
});
