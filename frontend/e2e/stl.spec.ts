// Issues #5–#7, #9, #10, #15–#17 end to end against a real TRex server (Docker test image in CI).
import { expect, test, type Locator, type Page } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { execFileSync } from "node:child_process";
import dgram from "node:dgram";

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

const MAIN = "E2E TRex";

// #44: Start opens Telemetry by default. Most flows here drive several steps on the Traffic
// page, so they start with the option off; the #43/#44 test turns it on in the UI.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    const key = "trex-gui.open-telemetry-after-start";
    if (localStorage.getItem(key) === null) localStorage.setItem(key, "false");
  });
});
const row = (page: Page, name: string) => page.getByTestId(`server-${name}`);

/** Open the Server page with every server disconnected (earlier tests may leave some). */
async function openFresh(page: Page) {
  await page.goto("/#/server");
  await expect(page.getByRole("region", { name: "Server database" })).toBeVisible();
  const disconnect = page
    .getByRole("table", { name: "Saved servers" })
    .getByRole("button", { name: "Disconnect" });
  while ((await disconnect.count()) > 0) {
    await disconnect.first().click();
    await page.waitForTimeout(200);
  }
  await expect(page.getByText("No server connected")).toBeVisible();
}

/** Make sure a server entry exists in the database (#18); add it through the form if not. */
async function ensureServer(
  page: Page,
  name: string,
  o: { host: string; rpc?: number; async?: number; user?: string },
) {
  if ((await row(page, name).count()) > 0) return;
  await page.getByRole("button", { name: "Add server" }).click();
  const form = page.getByRole("form", { name: "Save server" });
  await form.getByLabel("Name", { exact: true }).fill(name);
  await form.getByLabel("Host", { exact: true }).fill(o.host);
  await form.getByLabel("RPC port").fill(String(o.rpc ?? 4501));
  await form.getByLabel("Async port").fill(String(o.async ?? 4500));
  await form.getByLabel("Username").fill(o.user ?? "e2e");
  await form.getByLabel("Timeout (s)").fill("10"); // slack for TRex under emulation
  await form.getByRole("button", { name: "Save server" }).click();
  await expect(row(page, name)).toBeVisible();
}

/** Connect a saved server from the Server page and wait for its details. */
async function connectServer(
  page: Page,
  name: string,
  o: { host: string; rpc?: number; async?: number; user?: string },
) {
  await ensureServer(page, name, o);
  await row(page, name).getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId(`server-version-${name}`)).toHaveText(/^v3\./);
}

async function disconnectServer(page: Page, name: string) {
  await openPage(page, "Server");
  await row(page, name).getByRole("button", { name: "Disconnect" }).click();
  await expect(row(page, name).getByRole("button", { name: "Connect" })).toBeVisible();
}

/** Switch pages through the main navigation (#17). */
const PAGE_IDS = {
  Server: "server",
  "Traffic Profile": "traffic",
  Telemetry: "telemetry",
  Logs: "logs",
  Reports: "reports",
};
async function openPage(page: Page, name: keyof typeof PAGE_IDS) {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: new RegExp(`^${name}(\\s|$)`) }).click(); // Logs may carry an error badge
  await expect(page).toHaveURL(new RegExp(`#/${PAGE_IDS[name]}$`));
}

/**
 * Set group 1 of the server in ``scope`` (#21): source -> destination, one or both directions.
 * The groups are stored with the server entry on the GUI server.
 */
async function useGroup(scope: Page | Locator, o: { src?: number; dst?: number; both: boolean }) {
  const card = scope.getByRole("region", { name: "Port groups", exact: true });
  await card.getByRole("button", { name: "Edit groups" }).click();
  await card.getByLabel("Source port of group 1 pair 1").selectOption(String(o.src ?? 0));
  await card.getByLabel("Destination port of group 1 pair 1").selectOption(String(o.dst ?? 1));
  await card.getByLabel("Direction of group 1").selectOption(o.both ? "both" : "one");
  await card.getByRole("button", { name: "Save groups" }).click();
  await expect(card.getByRole("button", { name: "Edit groups" })).toBeVisible();
}

test("refused connection shows a distinct error (#5)", async ({ page }) => {
  await openFresh(page);
  await ensureServer(page, "E2E refused", { host: HOST!, rpc: 4999 });
  await row(page, "E2E refused").getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("alert")).toContainText("Connection refused or host unreachable");
  await expect(page.getByRole("alert")).toContainText("E2E refused:");
  // the bridge records the failed attempt in the event log (#10)
  await openPage(page, "Logs");
  const log = page.getByRole("table", { name: "Events" });
  await expect(log).toContainText("connection refused");
  await expect(log).toContainText("API");
  await shot(page, "connect-refused");
});

test("connect, acquire, load, transmit, control and release (#5 #6 #7)", async ({ page }) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");

  // ports view: force-acquire both ports (a previous run may have left an owner)
  await expect(page.getByRole("table", { name: "Port list" }).getByRole("row")).toHaveCount(3);
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("0");

  // only port 0 transmits: group 0 -> 1 in one direction (#21)
  await useGroup(page, { both: false });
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
  await disconnectServer(page, MAIN);
});

test("start clears the counters and opens Telemetry for the group (#43 #44)", async ({ page }) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await useGroup(page, { both: false });
  await page.getByLabel(/Profile file/).fill(PROFILE);
  await page.getByLabel(/Tunables/).fill("pps=1000");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("1");

  const option = page.getByLabel("Open Telemetry after start");
  await expect(option).not.toBeChecked(); // off for this suite (beforeEach)
  await option.check();
  await page.getByLabel("Multiplier").fill("1");
  await page.getByRole("button", { name: "Start", exact: true }).click();

  // #44: the Telemetry page of this group, with only its ports
  await expect(page).toHaveURL(/#\/telemetry\?server=[^&]+&group=/);
  const bar = page.getByRole("status", { name: "Port group filter" });
  await expect(bar).toContainText("ports 0 → 1");
  await expect(page.getByTestId("opackets-0")).not.toHaveText("0");
  await shot(page, "telemetry-after-start");
  await bar.getByRole("button", { name: "Show all ports" }).click();
  await expect(page).toHaveURL(/#\/telemetry\?server=[^&]+$/);
  await expect(bar).toHaveCount(0);

  // #43: the bridge cleared the counters before the start
  await openPage(page, "Logs");
  await expect(page.getByRole("table", { name: "Events" })).toContainText(
    "Counters cleared before the start (ports [0])",
  );

  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await expect(youTags(page)).toHaveCount(0);
  await disconnectServer(page, MAIN);
});

const PGID_PROFILE = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../backend/tests/profiles/udp_pgid.py",
);

test("live telemetry, pg_id latency and event log (#9 #10)", async ({ page }) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");

  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await useGroup(page, { both: false });
  await page.getByLabel(/Profile file/).fill(PGID_PROFILE);
  await page.getByLabel(/Tunables/).fill("pps=500");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("2");
  await page.getByLabel("Duration (s)").fill("8");
  await page.getByRole("button", { name: "Start", exact: true }).click();

  // charts and counters update live (#9)
  await openPage(page, "Telemetry");
  await expect(page.getByRole("region", { name: "Server totals" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Per-stream statistics (pg_id)" })).toBeVisible();
  await page.getByLabel("Measure").selectOption("pps");
  const pps = page.getByRole("img", { name: /^Transmitted \(TX\) by port/ });
  await expect(pps).toHaveAccessibleName(/Port 0 [1-9][\d.]* (k?)pps, Port 1 0 pps/);
  // RX by port: loopback, port 1 receives what port 0 sends
  await expect(page.getByRole("img", { name: /^Received \(RX\) by port/ })).toHaveAccessibleName(
    /Port 1 [1-9][\d.]* (k?)pps/,
  );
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
  await expect(pps.getByRole("status")).toContainText("Port 0");
  await expect(pps.getByRole("status")).toContainText("Port 1");
  await shot(page, "telemetry");

  // the duration elapses -> TRex sends an async event that reaches the log (#10)
  await openPage(page, "Traffic Profile");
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

  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await disconnectServer(page, MAIN);
});

test("profile library: pick and run TRex example profiles (#15)", async ({ page }) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await useGroup(page, { both: false });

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
  await openPage(page, "Traffic Profile");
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
  await disconnectServer(page, MAIN);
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
  await connectServer(page, MAIN, { host: HOST! });

  const stopAll = page.getByRole("button", { name: /^■ Stop traffic/ });
  for (const name of ["Telemetry", "Logs", "Server"] as const) {
    await openPage(page, name);
    await expect(stopAll).toBeEnabled(); // running traffic, not ours, any page
  }
  await openPage(page, "Traffic Profile");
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

  await disconnectServer(page, MAIN);
});

/** Set a port's LLDP/CDP switch (#26). It shows the bridge's stored state, so it flips once
 *  the change is saved; set it rather than toggle, as an earlier run may have left it on. */
async function setDiscovery(page: Page, port: number, on: boolean) {
  const sw = page.getByLabel(`LLDP/CDP discovery on port ${port}`);
  await expect(sw).toBeEnabled();
  if ((await sw.isChecked()) !== on) await sw.click();
  await expect(sw).toBeChecked({ checked: on });
}

test("port names, LLDP/CDP neighbors and group rename (#25 #26 #27)", async ({ page }) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);

  // #25: name a port; group and role are separate columns
  await page.getByRole("button", { name: "Rename port 1" }).click();
  await page.getByLabel("Name of port 1").fill("east");
  await page.getByLabel("Name of port 1").press("Enter");
  await expect(page.getByTestId("port-name-1")).toHaveText("east");
  await expect(page.getByTestId("group-of-1")).toHaveText(/^Ports 0↔1$/);
  await expect(page.getByTestId("role-1")).toHaveText("Destination ← 0");

  // #26: discovery on both looped ports -> each sees the other via LLDP and CDP
  for (const p of [0, 1]) await setDiscovery(page, p, true);
  await expect(page.getByTestId("neighbor-0")).toContainText(`${MAIN} · Port 1`, { timeout: 30_000 });
  await expect(page.getByTestId("neighbor-0")).toContainText("LLDP");
  await expect(page.getByTestId("neighbor-0")).toContainText("CDP");
  await expect(page.getByTestId("neighbor-1")).toContainText(`${MAIN} · Port 0`);
  const nbrs = page.getByRole("table", { name: "LLDP/CDP neighbors" });
  await expect(nbrs.getByTestId("nbr-0-LLDP")).toContainText("Port 1 (east)"); // our port name
  await shot(page, "lldp-cdp-neighbors");

  // #27: rename a group directly
  const groups = page.getByRole("region", { name: "Port groups", exact: true });
  await groups.getByRole("button", { name: "Rename group Ports 0↔1" }).click();
  await groups.getByLabel("New name for group Ports 0↔1").fill("Lab pair");
  await groups.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("region", { name: "Traffic Lab pair", exact: true })).toBeVisible();

  // clean up: discovery off, names and groups back to defaults, release
  for (const p of [0, 1]) await setDiscovery(page, p, false);
  await expect(page.getByRole("table", { name: "LLDP/CDP neighbors" })).toHaveCount(0);
  await page.getByRole("button", { name: "Rename port 1" }).click();
  await page.getByLabel("Name of port 1").fill("");
  await page.getByLabel("Name of port 1").press("Enter");
  await expect(page.getByTestId("port-name-1")).toHaveText("—");
  await groups.getByRole("button", { name: "Reset to TRex pairs" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await disconnectServer(page, MAIN);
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

const SECOND = process.env.E2E_TREX2; // "host:rpc:async" of a second TRex server

test("central dashboard: two TRex servers, one view by default, several on request (#18)", async ({
  page,
}) => {
  test.skip(!SECOND, "E2E_TREX2 (second TRex server) not set");
  const [host2, rpc2, async2] = SECOND!.split(":");
  const B = "E2E TRex 2";
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await connectServer(page, B, { host: host2, rpc: Number(rpc2), async: Number(async2) });
  await expect(row(page, MAIN)).toContainText("Connected · v3.08");
  await expect(row(page, B)).toContainText("Connected · v3.08");
  await expect(row(page, B)).toContainText(/just now|min ago/); // last connected

  // one server shown by default: the one connected last
  const shownSelect = page.getByLabel("Server shown");
  await expect(shownSelect).toHaveValue(/.+/);
  await expect(shownSelect.locator("option:checked")).toHaveText(/^E2E TRex 2/);
  await openPage(page, "Traffic Profile");
  await expect(page.getByRole("region", { name: `Server ${B}`, exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: `Server ${MAIN}`, exact: true })).toHaveCount(0);

  // several servers on request
  await page.getByLabel("Multiple servers").check();
  await page.getByLabel(`Show ${MAIN}`, { exact: true }).check();
  await page.getByLabel(`Show ${B}`, { exact: true }).check();
  const a = page.getByRole("region", { name: `Server ${MAIN}`, exact: true });
  const b = page.getByRole("region", { name: `Server ${B}`, exact: true });
  await expect(a).toBeVisible();
  await expect(b).toBeVisible();

  // traffic on B only, through B's own panels
  await b.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(b.getByRole("table", { name: "Port list" }).getByText("you", { exact: true })).toHaveCount(2);
  await b.getByRole("button", { name: "Remove all streams" }).click();
  await useGroup(b, { both: false });
  await b.getByLabel(/Profile file/).fill(PROFILE);
  await b.getByRole("button", { name: "Load profile" }).click();
  await expect(b.getByTestId("streams-0")).toHaveText("1");
  await b.getByLabel("Multiplier").fill("100pps");
  await b.getByRole("button", { name: "Start", exact: true }).click();
  await expect(b.getByTestId("state-0")).toHaveText("Transmitting");
  await expect(a.getByTestId("state-0")).not.toHaveText("Transmitting");

  // telemetry side by side
  await openPage(page, "Telemetry");
  const ta = page.getByRole("region", { name: `Server ${MAIN}`, exact: true });
  const tb = page.getByRole("region", { name: `Server ${B}`, exact: true });
  await tb.getByLabel("Measure").selectOption("pps");
  await ta.getByLabel("Measure").selectOption("pps");
  await expect(tb.getByRole("img", { name: /^Transmitted \(TX\)/ })).toHaveAccessibleName(
    /Port 0 [1-9][\d.]* (k?)pps/,
  );
  await expect(ta.getByRole("img", { name: /^Transmitted \(TX\)/ })).toHaveAccessibleName(
    /Port 0 0 pps, Port 1 0 pps/,
  );
  await shot(page, "dashboard-two-servers");

  // survives a reload (server database + connections on the bridge, view in the browser)
  await page.reload();
  await expect(page.getByRole("region", { name: `Server ${B}`, exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: `Server ${MAIN}`, exact: true })).toBeVisible();

  // header Stop: running traffic on the servers shown
  const stopAll = page.getByRole("button", { name: /^■ Stop traffic/ });
  await expect(stopAll).toHaveText(/Stop traffic \(1 port\)/);
  await stopAll.click();
  await expect(stopAll).toBeDisabled();
  await openPage(page, "Traffic Profile");
  await expect(page.getByRole("region", { name: `Server ${B}`, exact: true }).getByTestId("state-0")).toHaveText(
    "Streams loaded",
  );
  await page.getByRole("region", { name: `Server ${B}`, exact: true }).getByRole("button", { name: "Remove all streams" }).click();

  // delete an entry (with confirmation)
  await openPage(page, "Server");
  await ensureServer(page, "E2E refused", { host: HOST!, rpc: 4999 });
  await page.getByRole("button", { name: "Delete E2E refused" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(row(page, "E2E refused")).toHaveCount(0);

  await page.getByLabel("Multiple servers").uncheck();
  await disconnectServer(page, B);
  await disconnectServer(page, MAIN);
});

const FOUR = process.env.E2E_TREX4; // "host:rpc:async" of a 4-port TRex (pairs 0<->1, 2<->3)

test("port groups: two groups at once, then one group of two pairs, on a 4-port TRex (#21 #23)", async ({
  page,
}) => {
  test.skip(!FOUR, "E2E_TREX4 (4-port TRex server) not set");
  const [host4, rpc4, async4] = FOUR!.split(":");
  const Q = "E2E TRex 4-port";
  await openFresh(page);
  await connectServer(page, Q, { host: host4, rpc: Number(rpc4), async: Number(async4) });
  await openPage(page, "Traffic Profile");

  // TRex's default pairs, one traffic card per group
  const groups = page.getByRole("region", { name: "Port groups", exact: true });
  const reset = groups.getByRole("button", { name: "Reset to TRex pairs" });
  if (await reset.isVisible()) await reset.click(); // an earlier run may have left custom groups
  await expect(groups.getByText(/Using TRex's default pairs/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Traffic Ports 0↔1", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Traffic Ports 2↔3", exact: true })).toBeVisible();

  // group 1: 0 -> 1 one direction; group 2 renamed, 3 -> 2, both directions
  await groups.getByRole("button", { name: "Edit groups" }).click();
  await groups.getByLabel("Direction of group 1").selectOption("one");
  await groups.getByLabel("Name of group 2").fill("Uplink");
  await groups.getByLabel("Source port of group 2 pair 1").selectOption("3");
  await groups.getByLabel("Destination port of group 2 pair 1").selectOption("2");
  await groups.getByRole("button", { name: "Save groups" }).click();
  const a = page.getByRole("region", { name: "Traffic Ports 0↔1", exact: true });
  const b = page.getByRole("region", { name: "Traffic Uplink", exact: true });
  await expect(b).toBeVisible();
  await expect(b.getByTestId("group-summary-Uplink")).toContainText("Source 3 → destination 2");
  await expect(page.getByTestId("group-of-3")).toHaveText("Uplink");
  await expect(page.getByTestId("role-3")).toHaveText("Source → 2");

  // force-acquire all four ports (a previous run may have left an owner)
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(4);
  for (const g of [a, b]) await g.getByRole("button", { name: "Remove all streams" }).click();

  await a.getByLabel(/Profile file/).fill(PROFILE);
  await a.getByLabel(/Tunables/).fill("pps=300");
  await a.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("1");
  await expect(page.getByTestId("streams-1")).toHaveText("0"); // one direction: dst only receives

  await b.getByLabel("Search profiles").fill("imix");
  await b.getByRole("listbox", { name: "Profile library" }).selectOption({ label: "imix.py" });
  await b.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-3")).toHaveText("3");
  await expect(page.getByTestId("streams-2")).toHaveText("3");

  await a.getByRole("button", { name: "Start", exact: true }).click();
  await b.getByLabel("Multiplier").fill("200pps");
  await b.getByRole("button", { name: "Start", exact: true }).click();
  for (const p of [0, 2, 3]) await expect(state(page, p)).toHaveText("Transmitting");
  await expect(state(page, 1)).not.toHaveText("Transmitting");
  await shot(page, "port-groups-4port");

  // each group stops on its own
  await b.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(state(page, 3)).toHaveText("Streams loaded");
  await expect(state(page, 0)).toHaveText("Transmitting");
  await a.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");

  for (const g of [a, b]) await g.getByRole("button", { name: "Remove all streams" }).click();

  // #23: one group holding all four ports, paired by order (0 -> 1, 2 -> 3), one profile
  await groups.getByRole("button", { name: "Edit groups" }).click();
  await groups.getByRole("button", { name: "Remove group Uplink" }).click();
  await groups.getByRole("button", { name: "Add pair to group 1" }).click();
  await groups.getByLabel("Name of group 1").fill("All ports");
  await groups.getByLabel("Direction of group 1").selectOption("one");
  await groups.getByRole("button", { name: "Save groups" }).click();
  const all = page.getByRole("region", { name: "Traffic All ports", exact: true });
  await expect(all.getByTestId("group-summary-All ports")).toContainText("pairs 0 → 1, 2 → 3");
  await all.getByLabel(/Profile file/).fill(PROFILE);
  await all.getByRole("button", { name: "Load profile" }).click();
  for (const p of [0, 2]) await expect(page.getByTestId(`streams-${p}`)).toHaveText("1");
  for (const p of [1, 3]) await expect(page.getByTestId(`streams-${p}`)).toHaveText("0");
  await all.getByLabel("Multiplier").fill("100pps");
  await all.getByRole("button", { name: "Start", exact: true }).click();
  for (const p of [0, 2]) await expect(state(page, p)).toHaveText("Transmitting");
  await openPage(page, "Telemetry");
  for (const p of [1, 3]) await expect(page.getByTestId(`ipackets-${p}`)).not.toHaveText("0");
  await openPage(page, "Traffic Profile");
  await all.getByRole("button", { name: "Stop", exact: true }).click();
  for (const p of [0, 2]) await expect(state(page, p)).toHaveText("Streams loaded");
  await all.getByRole("button", { name: "Remove all streams" }).click();

  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await groups.getByRole("button", { name: "Reset to TRex pairs" }).click();
  await expect(groups.getByText(/Using TRex's default pairs/)).toBeVisible();
  await disconnectServer(page, Q);
});

const ASTF_SERVER = process.env.E2E_TREX_ASTF; // "host:rpc:async" of a TRex in ASTF mode (#8)

test("ASTF: LLDP/CDP neighbors, HTTP flows, counters and latency (#8 #29)", async ({ page }) => {
  test.skip(!ASTF_SERVER, "E2E_TREX_ASTF (TRex in ASTF mode) not set");
  const [hostA, rpcA, asyncA] = ASTF_SERVER!.split(":");
  const A = "E2E TRex ASTF";
  await openFresh(page);
  await connectServer(page, A, { host: hostA, rpc: Number(rpcA), async: Number(asyncA) });
  await openPage(page, "Traffic Profile");
  await expect(page.getByTestId(`mode-${A}`)).toHaveText("Advanced Stateful (ASTF)");
  await expect(page.getByRole("region", { name: "Port groups", exact: true })).toHaveCount(0);
  await expect(page.getByTestId("role-0")).toHaveText("Client side");
  await expect(page.getByTestId("role-1")).toHaveText("Server side");

  // ASTF takes the whole server (a previous run may have left an owner): no port selection (#36)
  await expect(page.getByTestId("astf-ports-note")).toContainText("all ports or none");
  await expect(page.getByLabel("Select all ports")).toHaveCount(0);
  await page.getByRole("button", { name: "Force acquire all…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  // LLDP/CDP on ASTF (#29): the looped ports see each other
  for (const p of [0, 1]) await setDiscovery(page, p, true);
  await expect(page.getByTestId("neighbor-0")).toContainText(`${A} · Port 1`, { timeout: 45_000 });
  await expect(page.getByTestId("neighbor-1")).toContainText(`${A} · Port 0`, { timeout: 45_000 });

  const card = page.getByRole("region", { name: "Traffic ASTF", exact: true });
  const clear = card.getByRole("button", { name: "Clear profile" });
  if (await clear.isEnabled()) await clear.click(); // leftovers of an earlier run

  const library = card.getByRole("listbox", { name: "Profile library" });
  await expect(card.getByLabel("Profile source")).toContainText(/TRex ASTF examples \(\d+\)/);
  await card.getByLabel("Search profiles").fill("http_simple");
  await library.selectOption({ label: "http_simple.py" });
  await card.getByRole("button", { name: "Load profile" }).click();
  await expect(card.getByTestId("astf-summary")).toContainText("profile loaded", { timeout: 30_000 });

  await card.getByLabel(/^Multiplier/).fill("20");
  await card.getByLabel("Latency (packets/s)").fill("100");
  await card.getByRole("button", { name: "Start", exact: true }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await expect(state(page, 1)).toHaveText("Transmitting");

  await openPage(page, "Telemetry");
  const flows = page.getByRole("region", { name: "Flows (ASTF)", exact: true });
  await expect(flows.getByTestId("astf-Connections")).not.toContainText(/^Connections0 opened/, {
    timeout: 30_000,
  });
  await expect(flows.getByTestId("astf-tiles")).toContainText("running");
  await expect(page.getByTestId("astf-latency-1")).toContainText(/µs|ms/, { timeout: 30_000 });
  await shot(page, "astf-telemetry");

  await openPage(page, "Traffic Profile");
  await card.getByLabel(/^Multiplier/).fill("40");
  await card.getByRole("button", { name: "Update rate" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await card.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(card.getByTestId("astf-summary")).toContainText("profile loaded", { timeout: 30_000 });
  await card.getByRole("button", { name: "Clear profile" }).click();
  await expect(card.getByTestId("astf-summary")).toContainText("no profile loaded");
  for (const p of [0, 1]) await setDiscovery(page, p, false);
  await page.getByRole("button", { name: "Release all" }).click();
  await expect(youTags(page)).toHaveCount(0);
  await disconnectServer(page, A);
});

const DAEMON_SERVER = process.env.E2E_TREX_DAEMON; // "host:daemon_port:rpc:async" (#30)

test("TRex daemon: start STL, stop, start ASTF from the Server page (#30)", async ({ page }) => {
  test.skip(!DAEMON_SERVER, "E2E_TREX_DAEMON (test image with --daemon) not set");
  const [host, dport, rpc, asyn] = DAEMON_SERVER!.split(":");
  const D = "E2E TRex daemon";
  await openFresh(page);
  if ((await row(page, D).count()) === 0) {
    await page.getByRole("button", { name: "Add server" }).click();
    const form = page.getByRole("form", { name: "Save server" });
    await form.getByLabel("Name", { exact: true }).fill(D);
    await form.getByLabel("Host", { exact: true }).fill(host);
    await form.getByLabel("RPC port").fill(rpc);
    await form.getByLabel("Async port").fill(asyn);
    await form.getByLabel("Username").fill("e2e");
    await form.getByLabel("Timeout (s)").fill("10");
    await form.getByLabel(/TRex daemon runs on this host/).check();
    await form.getByLabel("Daemon port").fill(dport);
    await form.getByLabel("Config file").fill("/etc/trex_cfg.yaml");
    await form.getByLabel("Cores (-c)").fill("1");
    await form.getByLabel(/Software mode/).check();
    await form.getByRole("button", { name: "Save server" }).click();
  }
  const r = row(page, D);
  const trex = page.getByTestId(`trex-state-${D}`);
  const stopIfRunning = async () => {
    await expect(trex).not.toHaveText("checking…", { timeout: 30_000 });
    if ((await trex.textContent())?.startsWith("Running")) {
      await r.getByRole("button", { name: "Stop TRex" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Stop TRex" }).click();
    }
    await expect(trex).toHaveText("Stopped", { timeout: 60_000 });
  };
  await stopIfRunning(); // TRex is down: the entry is still usable

  await r.getByRole("button", { name: "Start STL" }).click();
  await expect(trex).toHaveText("Running · STL", { timeout: 120_000 });
  await expect(r).toContainText("Connected · v3.08");
  await openPage(page, "Traffic Profile");
  await expect(page.getByTestId(`mode-${D}`)).toHaveText("Stateless (STL)");
  await expect(page.getByRole("table", { name: "Port list" }).getByRole("row")).toHaveCount(3);
  await openPage(page, "Server");
  await shot(page, "daemon-running");

  await r.getByRole("button", { name: "Stop TRex" }).click();
  await expect(page.getByRole("dialog")).toContainText("every session ends");
  await page.getByRole("dialog").getByRole("button", { name: "Stop TRex" }).click();
  await expect(trex).toHaveText("Stopped", { timeout: 60_000 });
  await expect(r).toContainText("Disconnected");

  await r.getByRole("button", { name: "Start ASTF" }).click();
  await expect(trex).toHaveText("Running · ASTF", { timeout: 120_000 });
  await openPage(page, "Traffic Profile");
  await expect(page.getByTestId(`mode-${D}`)).toHaveText("Advanced Stateful (ASTF)");
  await openPage(page, "Server");
  await r.getByRole("button", { name: "TRex log" }).click();
  await expect(page.getByRole("dialog", { name: `TRex log ${D}` })).toContainText("TRex");
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await stopIfRunning();
});

test("test report: recording starts the loaded traffic, stops it, PDF (#31, #33)", async ({
  page,
}) => {
  await openFresh(page);
  await connectServer(page, MAIN, { host: HOST! });
  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(youTags(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await useGroup(page, { both: false });
  await page.getByLabel(/Profile file/).fill(PGID_PROFILE);
  await page.getByLabel(/Tunables/).fill("pps=500");
  await page.getByRole("button", { name: "Load profile" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("2");
  await expect(state(page, 0)).toHaveText("Streams loaded");

  // the recording starts the loaded profile (#33) ...
  const rec = page.getByRole("group", { name: `Recording ${MAIN}` });
  await rec.getByRole("button", { name: /Record test/ }).click();
  await rec.getByLabel("Test name").fill("E2E report run");
  await rec.getByLabel("Note for the report").fill("pg_id flow + latency, no cable pulled");
  await expect(rec.getByLabel(/Start loaded traffic now, stop it at the end/)).toBeChecked();
  await rec.getByRole("button", { name: "Start recording" }).click();
  await expect(page.getByTestId(`recording-${MAIN}`)).toContainText("Recording · E2E report run");
  await expect(state(page, 0)).toHaveText("Transmitting");
  await page.waitForTimeout(6000); // a few samples

  // ... and ending it stops the traffic before the final readings
  await rec.getByRole("button", { name: "Stop and create report" }).click();
  const ready = page.getByTestId(`report-ready-${MAIN}`);
  await expect(ready).toContainText("E2E report run (PDF)", { timeout: 60_000 });
  await expect(state(page, 0)).toHaveText("Streams loaded");

  await openPage(page, "Reports");
  const row = page.getByTestId("report-E2E report run").first();
  await expect(row).toContainText(MAIN);
  await expect(row).toContainText("pg_id flow + latency");
  // a clean loopback run: no loss, no outage, so no convergence time either
  await expect(row.getByRole("cell").nth(4)).toHaveText("0");
  await expect(row.getByRole("cell").nth(5)).toHaveText("0");
  await expect(row.getByRole("cell").nth(6)).toHaveText("—");
  const href = await row.getByRole("link", { name: "Download PDF E2E report run" }).getAttribute("href");
  const pdf = await page.request.get(href!);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
  expect((await pdf.body()).subarray(0, 5).toString()).toBe("%PDF-");
  await shot(page, "reports");

  await row.getByRole("button", { name: "Delete report E2E report run" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await openPage(page, "Traffic Profile");
  await page.getByRole("button", { name: "Remove all streams" }).click();
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await disconnectServer(page, MAIN);
});

test("server list: export YAML and JSON, import a file (#35)", async ({ page }) => {
  await openFresh(page);
  const files = page.getByRole("group", { name: "Server list file" });
  for (const fmt of ["YAML", "JSON"]) {
    const download = page.waitForEvent("download");
    await files.getByRole("link", { name: `Export ${fmt}` }).click();
    const d = await download;
    expect(d.suggestedFilename()).toBe(`trex-gui-servers.${fmt.toLowerCase()}`);
    const text = await (await d.createReadStream()).toArray();
    expect(Buffer.concat(text).toString()).toContain("trex-gui-servers");
  }

  const name = "E2E imported";
  const yaml = `servers:\n  - name: ${name}\n    host: 192.0.2.10\n    daemon: {mode: ASTF}\n`;
  await page.getByLabel("Server list file to import").setInputFiles({
    name: "servers.yaml",
    mimeType: "application/yaml",
    buffer: Buffer.from(yaml),
  });
  await expect(files.getByRole("status")).toContainText(/Imported: (1 added, 0|0 added, 1) updated/);
  await expect(row(page, name)).toContainText("192.0.2.10");

  // an invalid file changes nothing and says why
  await page.getByLabel("Server list file to import").setInputFiles({
    name: "bad.yaml",
    mimeType: "application/yaml",
    buffer: Buffer.from("- name: no host\n"),
  });
  await expect(page.getByText("Server list not imported")).toBeVisible();
  await expect(row(page, "no host")).toHaveCount(0);

  await page.getByRole("button", { name: `Delete ${name}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(row(page, name)).toHaveCount(0);
});

/** An NTP server whose clock runs ``skewSec`` ahead (SNTP answer to each request). */
async function fakeNtp(skewSec: number): Promise<{ port: number; close: () => void }> {
  const sock = dgram.createSocket("udp4");
  const ntp = (t: number, buf: Buffer, at: number) => {
    const sec = Math.floor(t) + 2208988800;
    buf.writeUInt32BE(sec >>> 0, at);
    buf.writeUInt32BE(Math.floor((t % 1) * 2 ** 32) >>> 0, at + 4);
  };
  sock.on("message", (req, rinfo) => {
    const now = Date.now() / 1000 + skewSec;
    const r = Buffer.alloc(48);
    r[0] = (4 << 3) | 4; // version 4, server
    r[1] = 2; // stratum
    r.set([10, 0, 0, 1], 12);
    req.copy(r, 24, 40, 48); // originate = client's transmit
    ntp(now, r, 32);
    ntp(now, r, 40);
    sock.send(r, rinfo.port, rinfo.address);
  });
  await new Promise<void>((ok) => sock.bind(0, "127.0.0.1", ok));
  return { port: sock.address().port, close: () => sock.close() };
}

test("time reference: NTP offset on the Server page, NTP times in the log (#39)", async ({
  page,
}) => {
  const ntp = await fakeNtp(2); // 2 s ahead of the GUI server
  try {
    await page.goto("/#/server");
    const card = page.getByRole("region", { name: "Time reference" });
    await card.getByRole("combobox", { name: "Source" }).selectOption("ntp");
    await card.getByRole("textbox", { name: "NTP server" }).fill(`127.0.0.1:${ntp.port}`);
    await card.getByRole("button", { name: "Save and check" }).click();
    const status = card.getByTestId("timeref-status");
    await expect(status).toContainText(`NTP 127.0.0.1:${ntp.port} (stratum 2, ref 10.0.0.1)`);
    const offset = Number((await status.textContent())!.match(/offset \+([\d.]+) ms/)![1]);
    expect(offset).toBeGreaterThan(1950);
    expect(offset).toBeLessThan(2050);
    await shot(page, "time-reference");

    await openPage(page, "Logs");
    await expect(page.getByRole("columnheader", { name: "Time (NTP)" })).toBeVisible();
    await expect(page.getByRole("table", { name: "Events" })).toContainText(
      `Time reference: NTP 127.0.0.1:${ntp.port}`,
    );
  } finally {
    ntp.close();
    // back to no reference
    const r = await page.request.put("/api/timeref", {
      data: { source: "none", ntp_server: null, ptp_socket: "/var/run/ptp4lro", ptp_domain: 0 },
    });
    expect(r.status()).toBe(200);
  }
});
