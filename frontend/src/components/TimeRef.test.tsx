// Issue #39: NTP/PTP time reference on the Server page; the Logs page shows reference time.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { TrexEvent } from "../api/types";
import { formatTime } from "../lib/format";
import { clockOffset, formatOffset, timeRefText } from "../lib/timeRef";
import { installFakeBridge, timeRefStatus } from "../test/fakeBridge";
import { EventLog } from "./EventLog";

describe("time reference (#39)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("texts and offsets", () => {
    expect(formatOffset(12.46)).toBe("+12.5 ms");
    expect(formatOffset(-250)).toBe("-250 ms");
    expect(timeRefText(null)).toBe("Not measured yet");
    expect(timeRefText(timeRefStatus())).toBe(
      "NTP ntp.lab (stratum 2, ref 10.0.0.1) · GUI clock offset +12.5 ms ±0.4 ms",
    );
    expect(timeRefText(timeRefStatus({ ok: false, message: "no answer" }))).toBe("no answer");
    expect(
      timeRefText(
        timeRefStatus({
          source: "ptp",
          reference: "PTP grandmaster ea2819.fffe.b73883 (domain 0)",
          offset_ms: 0,
          ptp_port_state: "SLAVE",
          ptp_master_offset_ns: -1450,
        }),
      ),
    ).toBe("PTP grandmaster ea2819.fffe.b73883 (domain 0) · port SLAVE · offset to master -1,450 ns");
    expect(clockOffset(timeRefStatus())).toBe(0.0125);
    expect(clockOffset(timeRefStatus({ ok: false }))).toBe(0); // failed: GUI clock
    expect(clockOffset(null)).toBe(0);
  });

  it("sets an NTP server on the Server page and shows the measurement", async () => {
    window.location.hash = "#/server";
    const bridge = installFakeBridge();
    render(<App />);
    const card = within(await screen.findByRole("region", { name: "Time reference" }));
    expect(card.queryByTestId("timeref-status")).not.toBeInTheDocument(); // off
    fireEvent.change(card.getByLabelText("Source"), { target: { value: "ntp" } });
    fireEvent.change(card.getByLabelText("NTP server"), { target: { value: "ntp.lab" } });
    fireEvent.click(card.getByRole("button", { name: "Save and check" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/timeref")[0]?.body).toEqual({
        source: "ntp",
        ntp_server: "ntp.lab",
        ptp_socket: "/var/run/ptp4lro",
        ptp_domain: 0,
      }),
    );
    expect(await card.findByTestId("timeref-status")).toHaveTextContent(
      "GUI clock offset +12.5 ms",
    );
    fireEvent.click(card.getByRole("button", { name: "Check now" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/timeref/check")).toHaveLength(1));
  });

  it("PTP asks for the ptp4l socket and domain", async () => {
    window.location.hash = "#/server";
    const bridge = installFakeBridge();
    render(<App />);
    const card = within(await screen.findByRole("region", { name: "Time reference" }));
    fireEvent.change(card.getByLabelText("Source"), { target: { value: "ptp" } });
    fireEvent.change(card.getByLabelText("Domain"), { target: { value: "24" } });
    fireEvent.click(card.getByRole("button", { name: "Save and check" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/timeref")[0]?.body).toMatchObject({
        source: "ptp",
        ptp_socket: "/var/run/ptp4lro",
        ptp_domain: 24,
      }),
    );
  });

  it("the log shows reference time when NTP works", () => {
    const ev: TrexEvent = {
      timestamp: 1_700_000_000.1,
      severity: "info",
      source: "server",
      message: "Link Down on port 1",
      server: null,
      seq: 1,
    } as TrexEvent;
    const { rerender } = render(<EventLog events={[ev]} onClear={() => {}} />);
    const table = within(screen.getByRole("table", { name: "Events" }));
    expect(table.getByRole("columnheader", { name: "Time" })).toBeInTheDocument();
    expect(table.getByText(formatTime(ev.timestamp))).toBeInTheDocument();
    rerender(<EventLog events={[ev]} onClear={() => {}} clock={timeRefStatus()} />);
    expect(table.getByRole("columnheader", { name: "Time (NTP)" })).toBeInTheDocument();
    expect(table.getByText(formatTime(ev.timestamp + 0.0125))).toBeInTheDocument();
  });
});
