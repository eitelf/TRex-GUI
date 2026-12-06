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

  it("groups the data into labeled sections", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    const telemetry = screen.getByRole("region", { name: "Telemetry" });
    const cards = within(telemetry)
      .getAllByRole("region")
      .map((r) => r.getAttribute("aria-label"));
    expect(cards).toEqual([
      "Server totals",
      "Rates over time",
      "Per-port counters",
      "Per-stream statistics (pg_id)",
    ]);
    const totals = screen.getByRole("region", { name: "Server totals" });
    expect(within(totals).getByRole("group", { name: "Throughput" })).toHaveTextContent(
      /TX rate.*RX rate/,
    );
    expect(within(totals).getByRole("group", { name: "Load and errors" })).toHaveTextContent(
      /CPU utilization.*RX drop rate.*Errors/,
    );
    // Clear counters lives with the counters it clears
    const counters = screen.getByRole("region", { name: "Per-port counters" });
    expect(within(counters).getByRole("button", { name: "Clear counters" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Rates over time" })).toHaveTextContent(
      /one line per port/,
    );
  });

  it("waits for the first sample, then shows global tiles and per-port counters", async () => {
    const { push } = await renderLive();
    expect(screen.getByText(/Waiting for the first statistics sample/)).toBeInTheDocument();
    push({ type: "stats", data: snapshot(100, 1000) });

    const tiles = screen.getByText("TX rate").closest(".tile")!;
    expect(tiles).toHaveTextContent("672.00 kbps"); // L1
    expect(tiles).toHaveTextContent("1.00 kpps");
    expect(tiles).toHaveTextContent("L2 512.00 kbps");
    expect(screen.getByText("CPU utilization").closest(".tile")).toHaveTextContent("12.5 %");
    expect(screen.getByText("Errors").closest(".tile")).toHaveTextContent("0");

    // split by quantity, TX and RX side by side (#22)
    const tables = [
      "Packet rate",
      "Bit rate L1 (on the wire)",
      "Bit rate L2 (frames)",
      "Packets",
      "Bytes",
      "Error counters",
    ];
    for (const name of tables) {
      const table = screen.getByRole("table", { name });
      const heads = within(table).getAllByRole("columnheader").map((h) => h.textContent);
      expect(heads.slice(0, 3)).toEqual(["Port", "TX", "RX"]);
      expect(within(table).getAllByRole("row")).toHaveLength(4); // header, port 0, port 1, total
    }
    // rates in the first row, counts below; never more than 3 in a row (#37)
    const rowNames = (i: number) =>
      within(screen.getByTestId(`counter-row-${i}`))
        .getAllByRole("table")
        .map((t) => t.getAttribute("aria-label"));
    expect(rowNames(0)).toEqual(tables.slice(0, 3));
    expect(rowNames(1)).toEqual(tables.slice(3));
    const rate = within(screen.getByRole("table", { name: "Packet rate" }));
    expect(rate.getAllByRole("row")[1]).toHaveTextContent(/0\s*1.00 kpps\s*0 pps/); // port 0 sends
    expect(screen.getByTestId("opackets-0")).toHaveTextContent("100,000");
    expect(screen.getByTestId("ipackets-1")).toHaveTextContent("100,000");
    expect(screen.getByTestId("opackets-Total")).toHaveTextContent("100,000");
  });

  it("all ports: one line per port in TX and RX charts, each port its own colour", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    push({ type: "stats", data: snapshot(101, 2000) });
    fireEvent.change(screen.getByLabelText("Measure"), { target: { value: "pps" } });
    const tx = chart(/^Transmitted \(TX\) by port/);
    const rx = chart(/^Received \(RX\) by port/);
    expect(tx).toHaveAccessibleName(/Port 0 2.00 kpps, Port 1 0 pps/);
    expect(rx).toHaveAccessibleName(/Port 0 0 pps, Port 1 2.00 kpps/); // loopback 0 -> 1
    push({ type: "stats", data: snapshot(102, 3000) });
    expect(tx).toHaveAccessibleName(/Port 0 3.00 kpps/);

    // legend + line colours: port 0 = slot 1, port 1 = slot 2 (colour follows the port)
    const figure = tx.closest("figure")!;
    const legend = [...figure.querySelectorAll(".legend-item")].map((l) => l.textContent);
    expect(legend).toEqual(["Port 0", "Port 1"]);
    // up to 4 lines also get direct end labels (dataviz rule)
    const ends = [...figure.querySelectorAll("text.end-label")].map((l) => l.textContent);
    expect(ends.sort()).toEqual(["Port 0", "Port 1"]);
    const strokes = [...figure.querySelectorAll("path.line")].map(
      (pth) => (pth as SVGPathElement).style.stroke,
    );
    expect(strokes).toEqual(["var(--series-1)", "var(--series-2)"]);
    // the per-port table carries the same colours
    const swatches = [
      ...screen.getByRole("table", { name: "Packets" }).querySelectorAll(".swatch"),
    ];
    expect(swatches.map((sw) => (sw as HTMLElement).style.background)).toEqual([
      "var(--series-1)",
      "var(--series-2)",
    ]);

    // crosshair tooltip lists every port
    fireEvent.focus(tx);
    fireEvent.keyDown(tx, { key: "ArrowLeft" });
    const tip = within(tx).getByRole("status");
    expect(tip).toHaveTextContent("Port 02.00 kpps");
    expect(tip).toHaveTextContent("Port 10 pps");
    fireEvent.keyDown(tx, { key: "Escape" });
    expect(within(tx).queryByRole("status")).not.toBeInTheDocument();
  });

  it("total and single-port scopes show TX vs RX in one chart", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    fireEvent.change(screen.getByLabelText("Measure"), { target: { value: "pps" } });
    fireEvent.change(screen.getByLabelText("Scope"), { target: { value: "1" } });
    expect(chart(/^TX and RX · port 1 · Packet rate/)).toHaveAccessibleName(
      /TX 0 pps, RX 1.00 kpps/,
    );
    fireEvent.change(screen.getByLabelText("Scope"), { target: { value: "total" } });
    expect(chart(/^TX and RX · total of all ports/)).toHaveAccessibleName(
      /TX 1.00 kpps, RX 1.00 kpps/,
    );
    fireEvent.change(screen.getByLabelText("Measure"), { target: { value: "bps_l2" } });
    expect(chart(/^TX and RX · total of all ports · Bit rate, L2/)).toHaveAccessibleName(
      /TX 512.00 kbps/,
    );
  });

  it("pause freezes the charts while numbers stay live; resume catches up", async () => {
    const { push } = await renderLive();
    push({ type: "stats", data: snapshot(100, 1000) });
    fireEvent.change(screen.getByLabelText("Measure"), { target: { value: "pps" } });
    fireEvent.click(screen.getByRole("button", { name: "Pause charts" }));
    push({ type: "stats", data: snapshot(101, 5000) });
    expect(chart(/^Transmitted \(TX\)/)).toHaveAccessibleName(/Port 0 1.00 kpps/);
    expect(screen.getByText("TX rate").closest(".tile")).toHaveTextContent("5.00 kpps");
    expect(screen.getByText(/Charts paused at/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Resume charts" }));
    expect(chart(/^Transmitted \(TX\)/)).toHaveAccessibleName(/Port 0 5.00 kpps/);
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
