import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const success = JSON.parse(readFileSync(join(here, "../fixtures/frontend/success.json"), "utf8")) as unknown;
const infeasible = JSON.parse(readFileSync(join(here, "../fixtures/frontend/infeasible.json"), "utf8")) as unknown;

async function silenceTiles(page: Page) {
  await page.route("https://tiles.openfreemap.org/**", (route) => route.abort());
}

test.beforeEach(async ({ page }) => {
  await silenceTiles(page);
});

test("plans a trip from the mocked API and syncs the stop list with the map", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "desktop layout");
  await page.goto("/?basemap=off");
  let optimizeCalls = 0;
  await page.route("**/api/v1/routes/optimize/", async (route) => {
    optimizeCalls += 1;
    const body = route.request().postDataJSON() as { initial_fuel_gallons: number; initial_fuel_price_per_gallon?: string };
    expect(body.initial_fuel_gallons).toBe(12.5);
    expect(body.initial_fuel_price_per_gallon).toBeUndefined();
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(success) });
  });
  await page.getByRole("button", { name: "25%" }).click();
  await expect(page.getByRole("spinbutton", { name: "Starting fuel" })).toHaveValue("12.5");
  await expect(page.getByText("125 mi")).toBeVisible();
  expect(optimizeCalls).toBe(0);
  await page.getByRole("button", { name: "Optimize route" }).click();
  await expect(page.getByText("$36.00").first()).toBeVisible();
  await expect(page.getByText("$12.00")).toBeVisible();
  await page.getByRole("button", { name: "Technical details" }).click();
  await expect(page.getByText("optimizer_ms")).toBeVisible();
  await expect(page.getByText("3.25 ms")).toBeVisible();
  const mapBox = await page.getByRole("region", { name: "Route map" }).boundingBox();
  expect(mapBox?.width ?? 0).toBeGreaterThan(1440 * 0.6);
  const listStop = page.getByRole("button", { name: /^1 Fixture Stop North/ });
  const marker = page.getByRole("button", { name: "Map stop 1, Fixture Stop North" });
  await expect(marker).toBeVisible();
  await marker.click();
  await expect(listStop).toHaveAttribute("aria-current", "true");
  await expect(page.locator(".maplibregl-popup").getByText("Purchase cost:")).toBeVisible();
  await expect(page.locator(".maplibregl-popup").getByText(/not a confirmed road/i)).toBeVisible();
  await listStop.click();
  await expect(listStop).toHaveAttribute("aria-current", "true");
});

test("shows provider errors and an infeasible route", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "desktop layout");
  const statuses = [
    [400, "Check the trip inputs"],
    [502, "Routing provider returned an unusable response"],
    [503, "Routing provider is unavailable"],
    [504, "Routing provider timed out"],
  ] as const;
  for (const [status, title] of statuses) {
    await page.unroute("**/api/v1/routes/optimize/");
    await page.route("**/api/v1/routes/optimize/", (route) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "x", message: `status ${status}` }, external_calls: { http_attempts: 1 } }),
      }),
    );
    await page.goto("/");
    await page.getByRole("button", { name: "Optimize route" }).click();
    await expect(page.getByRole("alert")).toContainText(title);
    await expect(page.getByRole("alert")).toContainText(`status ${status}`);
    await expect(page.getByText("Road distance")).toHaveCount(0);
  }
  await page.unroute("**/api/v1/routes/optimize/");
  await page.route("**/api/v1/routes/optimize/", (route) =>
    route.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify(infeasible) }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: "Optimize route" }).click();
  await expect(page.getByText("Infeasible fuel plan")).toBeVisible();
  await expect(page.getByText("Starting fuel cannot reach the first fueling location.")).toBeVisible();
  await expect(page.getByText("Distance", { exact: true })).toBeVisible();
  await expect(page.getByText("No recommended purchases on this plan.")).toBeVisible();
});

test("imports JSON without calling the API", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "desktop layout");
  let calls = 0;
  await page.route("**/api/v1/routes/optimize/", () => {
    calls += 1;
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Import JSON" }).click();
  await page.getByLabel("Optimize response JSON").fill(JSON.stringify(success));
  await page.getByRole("button", { name: "Show on map" }).click();
  await expect(page.getByText("Fixture Stop North").first()).toBeVisible();
  await expect(page.getByText("Basemap tiles did not load.")).toBeVisible();
  expect(calls).toBe(0);
});

test("mobile planner opens without horizontal overflow", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "mobile layout");
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Plan" })).toBeVisible();
  await expect(page.getByLabel("Starting location")).toBeHidden();
  await page.getByRole("button", { name: "Plan" }).click();
  await expect(page.getByLabel("Starting location")).toBeVisible();
  await page.getByRole("button", { name: "Swap locations" }).click();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("ignores a stale optimize response", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "desktop layout");
  let releaseFirst: (() => void) | undefined;
  const firstHeld = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  let count = 0;
  await page.route("**/api/v1/routes/optimize/", async (route) => {
    count += 1;
    if (count === 1) await firstHeld;
    const body = count === 1 ? infeasible : success;
    await route.fulfill({ status: count === 1 ? 422 : 200, contentType: "application/json", body: JSON.stringify(body) });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Optimize route" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Optimize route" }).click();
  await expect(page.getByText("Fixture Stop North").first()).toBeVisible();
  releaseFirst?.();
  await page.waitForTimeout(200);
  await expect(page.getByText("Fixture Stop North").first()).toBeVisible();
  await expect(page.getByText("Infeasible fuel plan")).toHaveCount(0);
});
