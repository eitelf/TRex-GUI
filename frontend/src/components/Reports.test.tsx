// Issue #31: record a test and get the PDF report.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { installFakeBridge, port, reportInfo } from "../test/fakeBridge";
import { elapsed } from "./RecordControl";
import { fmtMs, fmtUs } from "./ReportsPage";

describe("test reports (#31)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("formats", () => {
    expect(elapsed(65)).toBe("1:05");
    expect(elapsed(3723)).toBe("1:02:03");
    expect(fmtMs(2350)).toBe("2350.0 ms");
    expect(fmtMs(12_500)).toBe("12.50 s");
    expect(fmtMs(0)).toBe("—");
    expect(fmtUs(24_800)).toBe("24.80 ms");
    expect(fmtUs(42)).toBe("42 µs");
    expect(fmtUs(null)).toBe("—");
  });

  it("a recording can leave the traffic alone (#33)", async () => {
    window.location.hash = "#/telemetry";
    const bridge = installFakeBridge({ connected: true, ports: [port(0), port(1)] });
    render(<App />);
    const group = within(await screen.findByRole("group", { name: "Recording Lab A" }));
    fireEvent.click(group.getByRole("button", { name: /Record test/ }));
    const box = group.getByLabelText(/Start loaded traffic now, stop it at the end/);
    expect(box).toBeChecked();
    fireEvent.click(box);
    fireEvent.click(group.getByRole("button", { name: "Start recording" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/recording")[0]?.body).toMatchObject({ traffic: false }),
    );
  });

  it("records a test from the Telemetry page and offers the report", async () => {
    window.location.hash = "#/telemetry";
    const bridge = installFakeBridge({ connected: true, ports: [port(0), port(1)] });
    render(<App />);
    const group = within(await screen.findByRole("group", { name: "Recording Lab A" }));
    fireEvent.click(group.getByRole("button", { name: /Record test/ }));
    fireEvent.change(group.getByLabelText("Test name"), { target: { value: "Pull cable A" } });
    fireEvent.change(group.getByLabelText("Note for the report"), {
      target: { value: "unplug port 1 after 30 s" },
    });
    fireEvent.click(group.getByRole("button", { name: "Start recording" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/recording")[0]?.body).toEqual({
        title: "Pull cable A",
        note: "unplug port 1 after 30 s",
        traffic: true, // loaded traffic starts with the recording by default (#33)
      }),
    );
    expect(await group.findByTestId("recording-Lab A")).toHaveTextContent(
      /Recording · Pull cable A · 0:0\d/,
    );

    fireEvent.click(group.getByRole("button", { name: "Stop and create report" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/recording/stop")).toHaveLength(1));
    const ready = await group.findByTestId("report-ready-Lab A");
    expect(within(ready).getByRole("link", { name: /Pull cable A \(PDF\)/ })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/api\/reports\/rec\d+\/pdf$/),
    );
    expect(within(ready).getByRole("link", { name: "Reports page" })).toHaveAttribute(
      "href",
      "#/reports",
    );
  });

  it("the record control needs a connected server", async () => {
    window.location.hash = "#/traffic";
    installFakeBridge({ connected: true, ports: [port(0), port(1)] });
    render(<App />);
    const group = within(await screen.findByRole("group", { name: "Recording Lab A" }));
    expect(group.getByRole("button", { name: /Record test/ })).toBeEnabled();
  });

  it("lists reports with key results, PDF download and delete", async () => {
    window.location.hash = "#/reports";
    const bridge = installFakeBridge({ connected: true });
    bridge.state.reports = [
      reportInfo(),
      reportInfo({
        id: "rep2",
        title: "Clean run",
        total_lost: 0,
        outages: 0,
        longest_convergence_ms: 0,
        max_latency_us: 42,
      }),
    ];
    render(<App />);
    const table = within(await screen.findByRole("table", { name: "Reports" }));
    expect(table.getByTestId("report-Pull cable A")).toHaveTextContent(
      /Pull cable A.*Lab A.*1:05.*2,350.*1.*2350\.0 ms.*24\.80 ms.*0/,
    );
    expect(table.getByTestId("report-Clean run")).toHaveTextContent(/Clean run.*—.*42 µs/);
    expect(table.getByRole("link", { name: "Download PDF Pull cable A" })).toHaveAttribute(
      "href",
      "/api/reports/rep1/pdf",
    );
    fireEvent.click(table.getByRole("button", { name: "Delete report Clean run" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(bridge.callsTo("DELETE", "/reports/rep2")).toHaveLength(1));
    await waitFor(() => expect(table.queryByTestId("report-Clean run")).not.toBeInTheDocument());
  });

  it("empty list explains how to record", async () => {
    window.location.hash = "#/reports";
    installFakeBridge({});
    render(<App />);
    expect(await screen.findByText("No reports yet.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Test reports" })).toHaveTextContent("Record test…");
  });
});
