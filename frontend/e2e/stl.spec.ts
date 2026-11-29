// Issues #5, #6, #7 end to end against a real TRex server (Docker test image in CI).
import { expect, test, type Page } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";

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

test("refused connection shows a distinct error (#5)", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("RPC port").fill("4999");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("alert")).toContainText("Connection refused or host unreachable");
  await shot(page, "connect-refused");
});

test("connect, acquire, load, transmit, control and release (#5 #6 #7)", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Host").fill(HOST!);
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Timeout (s)").fill("10"); // slack for TRex under emulation
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("server-version")).toHaveText(/^v3\./);

  // ports view: force-acquire both ports (a previous run may have left an owner)
  await expect(page.getByRole("row")).toHaveCount(3);
  await page.getByRole("button", { name: "Force acquire…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Force acquire" }).click();
  await expect(page.getByText("you")).toHaveCount(2);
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
  await page.getByRole("button", { name: "Start" }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await shot(page, "transmitting");

  await page.getByRole("button", { name: "Pause" }).click();
  await expect(state(page, 0)).toHaveText("Paused");
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(state(page, 0)).toHaveText("Transmitting");
  await page.getByLabel("Multiplier").fill("2");
  await page.getByRole("button", { name: "Update rate" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(state(page, 0)).toHaveText("Streams loaded");

  await page.getByRole("button", { name: "Remove all streams" }).click();
  await expect(page.getByTestId("streams-0")).toHaveText("0");
  await page.getByLabel("Select all ports").check();
  await page.getByRole("button", { name: "Release" }).click();
  await expect(page.getByText("you")).toHaveCount(0);

  await page.emulateMedia({ colorScheme: "dark" }); // theme follows the OS (#5)
  await shot(page, "released-dark");
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("button", { name: "Connect" })).toBeVisible();
});
