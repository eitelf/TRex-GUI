// Issues #5–#7, #9, #10, #15–#17 end to end against a real TRex server (Docker test image in CI).
import { expect, test, type Page } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { execFileSync } from "node:child_process";

const HOST = process.env.E2E_TREX_HOST;
const PROFILE = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../backend/tests/profiles/udp_simple.py",
);
const SHOTS = process.env.E2E_SCREENSHOTS; // optional directory for review screenshots

test.skip(!HOST, "E2E_TREX_HOST not set");

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
}

const state = (page: Page, id: number) => page.getByTestId(`state-${id}`);

const youTags = (page: Page) =>
  page.getByRole("table", { name: "Port list" }).getByText("you", { exact: true });

/** Open the app disconnected (an earlier failed test may have left the bridge connected). */
async function openFresh(page: Page) {
  await page.goto("/#/server");
  const connect = page.getByRole("button", { name: "Connect" });
  const disconnect = page.getByRole("button", { name: "Disconnect" });
  await expect(connect.or(disconnect)).toBeVisible();
  if (await disconnect.isVisible()) await disconnect.click();
  await expect(connect).toBeVisible();
}

/** Switch pages through the main navigation (#17). */
async function openPage(page: Page, name: "Server" | "Traffic" | "Telemetry" | "Logs") {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: new RegExp(`^${name}`) }).click();
  await expect(page).toHaveURL(new RegExp(`#/${name.toLowerCase()}$`));
}

test("refused connection shows a distinct error (#5)", async ({ page }) => {
  await openFresh(page);
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("RPC port").fill("4999");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("alert")).toContainText("Connection refused or host unreachable");
  // the bridge records the failed attempt in the event log (#10)
  await openPage(page, "Logs");
  const log = page.getByRole("table", { name: "Events" });
  await expect(log).toContainText("connection refused");
  await expect(log).toContainText("API");
  await shot(page, "connect-refused");
});

test("connect, acquire, load, transmit, control and release (#5 #6 #7)", async ({ page }) => {
  await openFresh(page);
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Timeout (s)").fill("10"); // slack for TRex under emulation
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("server-version")).toHaveText(/^v3\./);
  await openPage(page, "Traffic");

  // ports view: force-acquire both ports (a previous run may have left an owner)
  await expect(page.getByRole("table", { name: "Port list" }).getByRole("row")).toHaveCount(3);
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("0");

  // only port 0 transmits
  await page.getByLabel("Select port 1").uncheck();
  await page.getByLabel(/Profile file/).fill(PROFILE);
  await page.getByLabel(/Tunables/).fill("pps=1000");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("1");
  await expect(state(page, 0)).toHaveText("Streams loaded");
  await shot(page, "profile-loaded");

  await page.getByLabel("Multiplier").fill("1");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await shot(page, "transmitting");

  await page.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Paused");
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await page.getByLabel("Multiplier").fill("2");
  await page.getByRole("button", { name: "Update rate" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");

  await page.getByRole("button", { name: "Remove all streams" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("0");
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await expect(youTags(page)).toHaveCount(0);

  await page.emulateMedia({ colorScheme: "dark" }); // theme follows the OS (#5)
  await shot(page, "released-dark");
  await openPage(page, "Server");
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("button", { name: "Connect" })).toBeVisible();
});

const PGID_PROFILE = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../backend/tests/profiles/udp_pgid.py",
);

test("live telemetry, pg_id latency and event log (#9 #10)", async ({ page }) => {
  await openFresh(page);
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Timeout (s)").fill("10");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("server-version")).toHaveText(/^v3\./);
  await openPage(page, "Traffic");

  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select port 1").uncheck();
  await page.getByLabel(/Profile file/).fill(PGID_PROFILE);
  await page.getByLabel(/Tunables/).fill("pps=500");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("2");
  await page.getByLabel("Duration (s)").fill("8");
  await page.getByRole("button", { name: "Start", exact: true }).click();

  // charts and counters update live (#9)
  await openPage(page, "Telemetry");
  const pps = page.getByRole("img", { name: /^Packet rate/ });
  await expect(pps).toHaveAccessibleName(/TX [1-9][\d.]* (k?)pps/);
  await expect(page.getByTestId("opackets-0")).not.toHaveText("0");
  await expect(page.getByTestId("ipackets-1")).not.toHaveText("0"); // loopback RX
  await expect(page.getByTestId("flow-7")).toBeVisible();
  await expect(page.getByTestId("latency-8")).toContainText("µs");

  // pause: chart summary freezes while counters keep moving
  await page.getByRole("button", { name: "Pause charts" }).click();
  await expect(page.getByText(/Charts paused at/)).toBeVisible();
  const frozen = await pps.getAttribute("aria-label");
  const before = await page.getByTestId("opackets-0").textContent();
  await expect(page.getByTestId("opackets-0")).not.toHaveText(before!);
  expect(await pps.getAttribute("aria-label")).toBe(frozen);
  await page.getByRole("button", { name: "Resume charts" }).click();

  // hover the chart: crosshair tooltip lists TX and RX
  await pps.scrollIntoViewIfNeeded(); // mouse coordinates are viewport-relative
  const box = (await pps.boundingBox())!;
  await page.mouse.move(box.x + box.width - 80, box.y + box.height / 2);
  await expect(pps.getByRole("status")).toContainText("TX");
  await expect(pps.getByRole("status")).toContainText("RX");
  await shot(page, "telemetry");

  // the duration elapses -> TRex sends an async event that reaches the log (#10)
  await openPage(page, "Traffic");
  await expect(page.getByTestId("state-0")).toHaveText("Streams loaded", { timeout: 60_000 });
  await openPage(page, "Logs");
  const log = page.getByRole("table", { name: "Events" });
  await expect(log.getByText("TRex server").first()).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Filter events").fill("zzz-no-match");
  await expect(page.getByText("No events match the filter.")).toBeVisible();
  await page.getByLabel("Filter events").fill("");
  await page.emulateMedia({ colorScheme: "dark" });
  await shot(page, "telemetry-dark");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(page.getByText("No events yet.")).toBeVisible();

  await openPage(page, "Traffic");
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await openPage(page, "Server");
  await page.getByRole("button", { name: "Disconnect" }).click();
});

test("profile library: pick and run TRex example profiles (#15)", async ({ page }) => {
  await openFresh(page);
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Timeout (s)").fill("10");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("server-version")).toHaveText(/^v3\./);
  await openPage(page, "Traffic");
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select port 1").uncheck();

  const library = page.getByRole("listbox", { name: "Profile library" });
  await expect(page.getByLabel("Profile source")).toContainText(/TRex examples \(1\d\d\)/);
  await page.getByLabel("Search profiles").fill("imix");
  await library.selectOption({ label: "imix.py" }); // field-engine example (STLVM)
  await expect(page.getByLabel(/Profile file/)).toHaveValue(/[\\/]stl[\\/]imix\.py$/);
  await shot(page, "profile-library");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("3");
  await page.getByLabel("Multiplier").fill("100pps");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await openPage(page, "Telemetry");
  await expect(page.getByTestId("opackets-0")).not.toHaveText("0");
  await openPage(page, "Traffic");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");
  await page.getByRole("button", { name: "Remove all streams" }).click();

  await page.getByLabel("Search profiles").fill("");
  await library.selectOption({ label: "udp_1pkt_simple.py" });
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("1");
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await openPage(page, "Server");
  await page.getByRole("button", { name: "Disconnect" }).click();
});

test("Stop works on traffic started elsewhere, on every page (#16)", async ({ page }) => {
  // another TRex client (not this GUI) starts traffic on port 0 and keeps owning it
  const out = execFileSync(
    process.env.E2E_PYTHON ?? "python",
    [path.resolve(path.dirname(fileURLToPath(import.meta.url)), "helpers/foreign_traffic.py"), HOST!],
    { encoding: "utf-8", env: process.env },
  );
  expect(out).toContain("started foreign traffic");

  await openFresh(page);
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Timeout (s)").fill("10");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("server-version")).toHaveText(/^v3\./);

  const stopAll = page.getByRole("button", { name: /^■ Stop traffic/ });
  for (const name of ["Telemetry", "Logs", "Server"] as const) {
    await openPage(page, name);
    await expect(stopAll).toBeEnabled(); // running traffic, not ours, any page
  }
  await openPage(page, "Traffic");
  await expect(state(page, 0)).toHaveText("Transmitting");
  await expect(page.getByRole("table", { name: "Port list" })).toContainText("e2e-console");
  await shot(page, "foreign-traffic");

  await stopAll.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Port 0: transmitting, owner e2e-console");
  await dialog.getByRole("button", { name: "Take over and stop" }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");
  await expect(stopAll).toBeDisabled();
  await expect(page.getByRole("table", { name: "Port list" })).not.toContainText("e2e-console");

  await openPage(page, "Server");
  await page.getByRole("button", { name: "Disconnect" }).click();
});

test("pages fit a phone-width screen (#17)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const hash of ["#/server", "#/traffic", "#/telemetry", "#/logs"]) {
    await page.goto(`/${hash}`);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `horizontal overflow on ${hash}`).toBeLessThanOrEqual(0);
  }
  await shot(page, "phone-logs");
});
