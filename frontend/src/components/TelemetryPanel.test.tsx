// Issue #9: live telemetry dashboard.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PgidStats } from "../api/types";
import { installFakeBridge, port, snapshot } from "../test/fakeBridge";

async function renderLive() {
  const bridge = installFakeBridge({ connected: true, ports: [port(0), port(1)] });
  render(<App />);
  await screen.findByRole("region", { name: "Telemetry" });
  await waitFor(() => expect(bridge.ws()).toBeDefined());
  const push = (msg: { type: string; [k: string]: unknown }) => act(() => bridge.ws()!.push(msg));
  return { bridge, push };
}

const chart = (name: RegExp) => screen.getByRole("img", { name });

describe("telemetry dashboard (#9)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/telemetry";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("waits for the first sample, then shows global tiles and per-port counters", async () => {
    const { push } = await renderLive();
    expect(screen.getByText(/Waiting for the first statistics sample/)).toBeInTheDocument();
    push({ type: "stats", data: snapshot(100, 1000) });

    const tiles = screen.getByText("TX rate").closest(".tile")!;
    expect(tiles).toHaveTextContent("672.00 kbps"); // L1 by default
    expect(tiles).toHaveTextContent("1.00 kpps");
    expect(screen.getByText("CPU utilization").closest(".tile")).toHaveTextContent("12.5 %");
    expect(screen.getByText("Errors").closest(".tile")).toHaveTextContent("0");

    fireEvent.change(screen.getByLabelText("Bit rate"), { target: { value: "l2" } });
    expect(screen.getByText("TX rate").closest(".tile")).toHaveTextContent("512.00 kbps");

    const table = screen.getByRole("table", { name: "Per-port statistics" });
    for (const h of ["TX pps", "RX pps", "TX L2", "TX L1", "RX L2", "RX L1", "TX errors", "RX errors"])
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    expect(screen.getByTestId("opackets-0")).toHaveTextContent("100,000");
    expect(screen.getByTestId("ipackets-1")).toHaveTextContent("100,000");
    expect(screen.getByTestId("opackets-Total")).toHaveTextContent("100,000");
  });

  it("charts update live from WebSocket samples and the crosshair lists TX and RX", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    push({ type: "stats", data: snapshot(101, 2000) });
    expect(chart(/^Packet rate/)).toHaveAccessibleName(/TX 2.00 kpps, RX 2.00 kpps/);
    push({ type: "stats", data: snapshot(102, 3000) });
    expect(chart(/^Packet rate/)).toHaveAccessibleName(/TX 3.00 kpps/);
    expect(chart(/^Bit rate \(L1\)/)).toHaveAccessibleName(/TX 2.02 Mbps/);

    const body = chart(/^Packet rate/);
    fireEvent.focus(body);
    fireEvent.keyDown(body, { key: "ArrowLeft" });
    const tip = within(body).getByRole("status");
    expect(tip).toHaveTextContent("TX2.00 kpps");
    expect(tip).toHaveTextContent("RX2.00 kpps");
    fireEvent.keyDown(body, { key: "Escape" });
    expect(within(body).queryByRole("status")).not.toBeInTheDocument();
  });

  it("pause freezes the charts while numbers stay live; resume catches up", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    fireEvent.click(screen.getByRole("button", { name: "Pause charts" }));
    push({ type: "stats", data: snapshot(101, 5000) });
    expect(chart(/^Packet rate/)).toHaveAccessibleName(/TX 1.00 kpps/);
    expect(screen.getByText("TX rate").closest(".tile")).toHaveTextContent("5.00 kpps");
    expect(screen.getByText(/Charts paused at/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Resume charts" }));
    expect(chart(/^Packet rate/)).toHaveAccessibleName(/TX 5.00 kpps/);
  });

  it("scope selects one port", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    fireEvent.change(screen.getByLabelText("Scope"), { target: { value: "1" } });
    expect(chart(/^Packet rate · port 1/)).toHaveAccessibleName(/TX 0 pps, RX 1.00 kpps/);
  });

  it("shows flow and latency statistics per pg_id when streams use them", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    expect(screen.getByText(/No packet-group \(pg_id\) statistics/)).toBeInTheDocument();

    const pgids: PgidStats = {
      timestamp: 100,
      flow: [
        {
          pg_id: 7,
          tx_pkts: 2023,
          rx_pkts: 2020,
          tx_bytes: 0,
          rx_bytes: 0,
          tx_pps: 499.5,
          rx_pps: 499.5,
          tx_bps: 0,
          rx_bps: 0,
          tx_bps_l1: 423539,
          rx_bps_l1: 423000,
        },
      ],
      latency: [
        {
          pg_id: 8,
          average: 644,
          jitter: 728,
          total_min: 37,
          total_max: 9285,
          last_max: 2200,
          dropped: 3,
          out_of_order: 1,
          dup: 0,
          seq_too_high: 1,
          seq_too_low: 1,
          histogram: { "10": 1 },
        },
      ],
      flow_rx_err: 0,
      flow_tx_err: 0,
      latency_old_flow: 0,
      latency_bad_hdr: 0,
    };
    push({ type: "pgids", data: pgids });
    expect(screen.getByTestId("flow-7")).toHaveTextContent(/7.*2,023.*2,020.*3.*500 pps/);
    expect(screen.getByTestId("latency-8")).toHaveTextContent(
      /8.*37 µs.*644 µs.*9.29 ms.*2.20 ms.*728 µs.*3.*1/,
    );
  });

  it("clear counters calls the bridge", async () => {
    const { bridge, push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    fireEvent.click(screen.getByRole("button", { name: "Clear counters" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/stats/clear")[0]?.body).toEqual({ ports: null }),
    );
  });
});
