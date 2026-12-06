// Issue #35: the server list can be exported as YAML/JSON and imported again.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { installFakeBridge } from "../test/fakeBridge";
import { importSummary } from "./ServerListFile";

async function renderServerPage() {
  window.location.hash = "#/server";
  const bridge = installFakeBridge();
  render(<App />);
  const group = within(await screen.findByRole("group", { name: "Server list file" }));
  return { bridge, group };
}

describe("server list import/export (#35)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("summary text", () => {
    expect(importSummary({ added: ["B"], updated: ["A"] })).toBe(
      "Imported: 1 added, 1 updated (B, A)",
    );
    expect(importSummary({ added: [], updated: [] })).toBe("Imported: 0 added, 0 updated");
  });

  it("offers YAML and JSON downloads", async () => {
    const { group } = await renderServerPage();
    expect(group.getByRole("link", { name: "Export YAML" })).toHaveAttribute(
      "href",
      "/api/servers/export?format=yaml",
    );
    expect(group.getByRole("link", { name: "Export JSON" })).toHaveAttribute(
      "href",
      "/api/servers/export?format=json",
    );
  });

  it("imports a picked file and shows what changed", async () => {
    const { bridge, group } = await renderServerPage();
    const yaml = "servers:\n  - name: Lab A\n    host: 10.0.0.1\n  - name: Lab C\n    host: c\n";
    const file = new File([yaml], "servers.yaml", { type: "application/yaml" });
    fireEvent.change(group.getByLabelText("Server list file to import"), {
      target: { files: [file] },
    });
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/servers/import")[0]?.body).toEqual({ file: yaml }),
    );
    expect(await group.findByRole("status")).toHaveTextContent(
      "Imported: 1 added, 1 updated (Lab C, Lab A)",
    );
    expect(await screen.findByTestId("server-Lab C")).toBeInTheDocument();
  });

  it("explains a rejected file", async () => {
    const { bridge, group } = await renderServerPage();
    bridge.on("POST /servers/import", () => ({
      status: 422,
      json: { code: "invalid_import", message: "entry 1: host: Field required" },
    }));
    fireEvent.change(group.getByLabelText("Server list file to import"), {
      target: { files: [new File(["- name: X"], "bad.yaml")] },
    });
    expect(await screen.findByText("Server list not imported")).toBeInTheDocument();
    expect(screen.getByText(/entry 1: host: Field required/)).toBeInTheDocument();
  });
});
