import { expect, test } from "@playwright/test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);

// Exercise real MapLibre rendering without a CDN, provider key or live tiles.
test.beforeEach(async ({ page }) => {
  page.setDefaultTimeout(8000);
  for (const asset of ["maplibre-gl.js", "maplibre-gl.css"]) {
    await page.route(`https://unpkg.com/maplibre-gl@4.7.1/dist/${asset}`, (route) =>
      route.fulfill({ path: require.resolve(`maplibre-gl/dist/${asset}`) })
    );
  }
  await page.route("**/style.json*", (route) => route.fulfill({
    json: { version: 8, sources: {}, layers: [{ id: "base", type: "background" }] },
  }));
});

test("mobile layout keeps search available when the map library fails", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/maplibre-gl.js", (route) => route.abort());
  await page.goto("/find-care");
  await expect(page.locator("#map-message")).toContainText("could not load");
  await expect(page.locator("#search-view")).toBeHidden();
  await expect(page.locator("#area-search")).toBeEditable();
  await expect(page.locator("#use-location")).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test("selecting a type shows a marker and Clear removes it", async ({ page }) => {
  await page.route("**/api/place-types", (route) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify({ place_types: [{ key: "vet_clinic", label: "Vet Clinic" }] }),
  }));
  await page.route("**/api/places/nearby*", (route) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify({
      total_count: 1,
      results: [{ id: 1, name: "Smoke Clinic", type: "vet_clinic", type_label: "Vet Clinic", lat: 31.52, lng: 74.36, distance_km: 1.2, address: "Test", phone: null, bookable: false, clinic_url: "/places/1" }],
    }),
  }));
  await page.route("**/api/geocode*", (route) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify({ results: [{ label: "Johar Town, Lahore, Pakistan", lat: 31.4697, lng: 74.2728 }] }),
  }));
  await page.goto("/find-care?lat=31.520&lng=74.360&radius=5");
  await expect(page.getByRole("button", { name: "5 km" })).toHaveClass(/is-selected/);
  await page.getByRole("button", { name: "Vet Clinic" }).click();
  await expect(page.locator(".place-card")).toHaveCount(1);
  await expect(page.locator(".place-card-meta")).toContainText("Vet Clinic");
  await expect(page.locator(".place-marker")).toHaveCount(1);
  await page.getByLabel("Search an area in Pakistan").fill("Johar Town, Lahore");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.locator("#area-search")).toHaveValue("Johar Town, Lahore");
  await expect(page.locator(".search-marker")).toHaveCount(1);
  const tenKm = page.getByRole("button", { name: "10 km", exact: true });
  await tenKm.click();
  await expect(tenKm).toHaveClass(/is-selected/);
  await expect(page).toHaveURL(/radius=10/);
  await page.reload();
  await expect(tenKm).toHaveClass(/is-selected/);
  await page.getByRole("button", { name: "Clear" }).click();
  await expect(page.locator("#area-search")).toHaveValue("");
  await expect(page.locator(".place-marker")).toHaveCount(0);
  await expect(page).toHaveURL(/\/find-care$/);
});


test("admin Edit for an existing place shows stored coordinates", async ({ page }) => {
  const username = process.env.MAP_ADMIN_USERNAME;
  const password = process.env.MAP_ADMIN_PASSWORD;
  const placeId = process.env.MAP_EXISTING_PLACE_ID;
  test.skip(!username || !password || !placeId, "Set MAP_ADMIN_USERNAME, MAP_ADMIN_PASSWORD, and MAP_EXISTING_PLACE_ID for the admin smoke test.");

  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto("/admin/places");
  await page.locator(`a[href="/admin/places/${placeId}/edit"]`).click();

  await expect(page.locator("#latitude")).toHaveValue(process.env.MAP_EXPECTED_LAT || "31.1906");
  await expect(page.locator("#longitude")).toHaveValue(process.env.MAP_EXPECTED_LNG || "74.4604");
  await expect(page.locator("#place-map")).toHaveAttribute("data-lat", process.env.MAP_EXPECTED_LAT || "31.1906");
  await expect(page.locator("#place-map")).toHaveAttribute("data-lng", process.env.MAP_EXPECTED_LNG || "74.4604");
  if (process.env.MAP_BROWSER_FIXTURES === "1") {
    await expect(page.locator("#business_id option:checked")).toContainText("Sample Group");
    await expect(page.locator('input[name="offerings"]:checked')).toHaveCount(2);
    await page.getByRole("link", { name: "Directory" }).click();
    await page.locator(".business-row summary").first().click();
    await page.getByRole("link", { name: "Add branch" }).click();
    await expect(page.locator("#business_id option:checked")).toContainText("Sample Group");
  }
});

test("category, animal and service filters follow the same branch across views", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires isolated directory fixtures");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/find-care?lat=31.191&lng=74.46&radius=5");
  await page.locator("#category-filter").selectOption("health");
  await page.locator("#care-filters summary").click();
  await page.locator("#species-filter").selectOption("cat");
  await page.getByLabel("Grooming").check();
  await expect(page.locator("#results")).toContainText("No places found nearby");
  await page.getByLabel("Grooming").uncheck();
  await page.getByLabel("Consultation").check();
  await expect(page.locator("#results")).toContainText("Sample");
  await expect(page).toHaveURL(/service=exam/);
  await page.reload();
  await expect(page.locator("#species-filter")).toHaveValue("cat");
  await expect(page.getByLabel("Consultation")).toBeChecked();
  await expect(page.locator(".place-marker")).toBeVisible();
  await page.locator("#search-view").click();
  await expect(page.locator("#search-status")).toContainText("Sorted by name");
  await expect(page.locator("#results")).toContainText("Sample");
  await page.locator("#results").getByText("Details →").click();
  const services = page.getByRole("region", { name: "Services at this location" });
  await expect(services).toContainText("Consultation");
  await expect(services).toContainText("Cats");
});

const origin = "/find-care?lat=31.191&lng=74.46&radius=5";

test("pet owner saves a branch, edits a private pet and applies map defaults", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires an isolated account database");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/places/" + process.env.MAP_EXISTING_PLACE_ID);
  await page.getByRole("link", { name: "Sign in to save" }).click();
  await page.getByRole("link", { name: "Create account" }).click();
  await page.getByLabel("Username").fill("fixture_owner");
  await page.getByLabel("Password", { exact: true }).fill("temporary-test-pass");
  await page.getByLabel("Confirm password").fill("temporary-test-pass");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("h1")).toHaveText("Sample");
  await page.getByRole("button", { name: "Save place" }).click();
  await expect(page.getByRole("button", { name: "Remove from saved" })).toBeVisible();
  await page.getByRole("link", { name: "My account" }).click();
  await expect(page.locator("#saved")).toContainText("Sample");
  await page.getByRole("link", { name: "Add a pet" }).click();
  await page.getByLabel("Pet name").fill("Milo");
  await page.getByLabel("Animal type").fill("Cats");
  await page.getByRole("button", { name: "Save pet" }).click();
  await expect(page.locator("#pets")).toContainText("Milo");
  await page.getByRole("link", { name: "Edit pet" }).click();
  await page.getByLabel("Pet name").fill("Bella");
  await page.getByRole("button", { name: "Save pet" }).click();
  await expect(page.locator("#pets")).toContainText("Bella");
  await page.getByLabel("Default radius").selectOption("10");
  await page.getByLabel("Start in list view").check();
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.locator("#radius_km")).toHaveValue("10");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.locator("#pets").getByRole("link", { name: "Find care" }).click();
  await expect(page.locator("#species-filter")).toHaveValue("cat");
  await expect(page.locator('[data-radius="10"]')).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator('[data-view="list"]')).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("link", { name: "My account" }).click();
  await page.locator("#saved").getByRole("button", { name: "Remove" }).click();
  await expect(page.locator("#saved")).not.toContainText("Sample");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await page.goto("/account");
  await expect(page).toHaveURL(/account\/login/);
});

test("explicit viewport search, marker selection, list and back navigation", async ({ page }) => {
  test.skip(!process.env.MAP_EXISTING_PLACE_ID, "Requires the synthetic branch");
  let calls = 0;
  page.on("request", request => {
    if (request.url().includes("/places/viewport?")) calls++;
  });
  await page.goto(origin);
  await expect(page.locator(".place-marker")).toBeVisible();
  await page.setViewportSize({ width: 820, height: 900 });
  const mapBox = await page.locator("#care-map").boundingBox();
  expect(mapBox.x).toBeGreaterThan(350);
  expect(mapBox.width).toBeGreaterThan(400);
  await page.setViewportSize({ width: 1280, height: 820 });
  await page.getByRole("button", { name: "3D", exact: true }).click();
  await expect(page.locator('[data-map-mode="3d"]')).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "2D", exact: true }).click();
  expect(calls).toBe(0);
  await page.locator("#search-view").click();
  await expect(page.locator("#search-status")).toContainText("Sorted by name");
  expect(calls).toBe(1);
  await expect(page.locator("#results .place-card-meta")).not.toContainText("km");
  await page.getByRole("button", { name: "Open Sample" }).click();
  await expect(page.locator("#results .is-current")).toContainText("Sample");
  await expect(page.locator(".maplibregl-popup")).toContainText("Directions");
  await page.locator('[data-view="list"]').click();
  await expect(page.locator(".map-section")).toBeHidden();
  await page.locator("#results").getByText("Details →").click();
  await expect(page.locator("h1")).toHaveText("Sample");
  await page.goBack();
  await expect(page.locator('[data-view="list"]')).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#results .place-card")).toHaveCount(1);
  await page.getByText("Show on map").click();
  await expect(page.locator(".maplibregl-popup")).toContainText("Sample");
  await page.locator('[data-radius="10"]').click();
  await expect(page).toHaveURL(/radius=10/);
  await expect(page).not.toHaveURL(/bounds=/);
});

test("mobile sheet, cluster chooser and clear", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const results = [1,2,3,4].map(id => ({
    id, name: "Clinic " + id, lat: 31.19, lng: 74.46, type: "vet_clinic",
    distance_km: 0.6, phone: "03000000000", clinic_url: "/places/" + id,
  }));
  await page.route("**/api/places/nearby*", route => route.fulfill({ json: { results, total_count: 4 } }));
  await page.goto(origin);
  const layout = page.locator(".find-care-layout");
  const handle = page.locator("#sheet-toggle");
  await handle.press("ArrowUp");
  await expect(layout).toHaveAttribute("data-sheet", "full");
  await handle.click();
  await expect(layout).toHaveAttribute("data-sheet", "collapsed");
  const box = await handle.boundingBox();
  await page.mouse.move(box.x + 40, box.y + 12);
  await page.mouse.down();
  await page.mouse.move(box.x + 40, box.y - 60);
  await page.mouse.up();
  await expect(layout).toHaveAttribute("data-sheet", "half");
  await handle.click();
  await page.getByRole("button", { name: "Explore 4 places" }).click();
  await page.getByRole("button", { name: "Clinic 4" }).click();
  await expect(page.locator(".maplibregl-popup .place-card-phone")).toHaveAttribute("href", "tel:03000000000");
  await handle.click();
  await expect(page.locator("#results .is-current")).toContainText("Clinic 4");
  await page.locator("#clear-map").click();
  await expect(page.locator(".place-cluster")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("no origin, GPS denial, provider error and empty results", async ({ page }) => {
  let requests = 0;
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (_, reject) => reject({ code: 1 });
  });
  await page.route("**/api/geocode*", route => route.fulfill({
    status: 502, json: { error: { message: "Area search is unavailable." } },
  }));
  await page.route("**/api/places/nearby*", route => {
    requests++;
    return route.fulfill({ json: { results: [], total_count: 0 } });
  });
  await page.goto("/find-care");
  await page.locator("#use-location").click();
  await expect(page.locator("#search-status")).toContainText("denied");
  await page.locator("#area-search").fill("Lahore");
  await page.locator("#area-search").press("Enter");
  await expect(page.locator("#area-search-status")).toContainText("unavailable");
  await page.locator("#search-view").click();
  await expect(page.locator("#view-hint")).toContainText("Zoom in");
  expect(requests).toBe(0);
  await page.locator(".maplibregl-canvas").click({ position: { x: 190, y: 185 } });
  await expect(page.locator("#results")).toContainText("No places found nearby");
  expect(requests).toBe(1);
});

test("late results after Clear cannot repopulate the map", async ({ page }) => {
  let release;
  const wait = new Promise(resolve => { release = resolve; });
  await page.route("**/api/places/nearby*", async route => {
    await wait;
    await route.fulfill({ json: { total_count: 1, results: [
      { id: 1, lat: 31.19, lng: 74.46, name: "Stale" },
    ] } });
  });
  const pending = page.waitForRequest("**/api/places/nearby*");
  await page.goto(origin);
  await pending;
  await page.locator("#clear-map").click();
  release();
  await expect(page.locator("#results")).toContainText("No search yet");
  await expect(page.locator(".place-marker")).toHaveCount(0);
});

test("list pagination and contact remain usable without WebGL", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 650 });
  await page.route("**/maplibre-gl.js", route => route.abort());
  await page.route("**/api/places/nearby*", route => {
    const offset = Number(new URL(route.request().url()).searchParams.get("offset"));
    const results = Array.from({ length: offset ? 1 : 100 }, (_, index) => ({
      id: offset + index + 1, name: "Shop " + (offset + index + 1), type: "pet_store",
      lat: 31.191, lng: 74.46, distance_km: 1, phone: "03000000000",
    }));
    return route.fulfill({ json: { results, total_count: 101 } });
  });
  await page.goto(origin);
  await page.locator('[data-view="list"]').click();
  await expect(page.locator(".results-summary")).toContainText("1–100 of 101");
  await page.getByText("Next page").click();
  await expect(page.locator("#results")).toContainText("Shop 101");
  await expect(page.locator(".place-card-phone")).toHaveAttribute("href", "tel:03000000000");
  await expect(page.locator("#results")).toContainText("Directions");
  await expect(page).toHaveURL(/offset=100/);
  await page.getByText("Previous page").click();
  await expect(page.locator("#results .place-card")).toHaveCount(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test("provider submission, private review and separate branch publication", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires an isolated provider database");
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/account/register");
  await page.getByLabel("Username").fill("provider_fixture");
  await page.getByLabel("Password", { exact: true }).fill("temporary-provider-pass");
  await page.getByLabel("Confirm password").fill("temporary-provider-pass");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("link", { name: "Business portal" }).click();
  await page.getByRole("link", { name: "Register a business" }).click();
  await page.locator("#business_name").fill("Willow Group");
  await page.locator("#name").fill("Willow Clinic");
  await page.locator("#place_type_id").selectOption({ label: "Vet Clinic" });
  await page.locator("#latitude").fill("31.51");
  await page.locator("#longitude").fill("74.31");
  await page.locator("#note").fill("Synthetic clinic manager");
  await page.locator("#proof").setInputFiles({
    name: "proof.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nfixture\n%%EOF"),
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole("button", { name: "Submit for review" }).click();
  await expect(page.getByText("Pending", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "My account" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();

  await page.setViewportSize({ width: 1280, height: 850 });
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto("/admin/reviews");
  await page.getByRole("link", { name: /Review #/ }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download private evidence" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
  await page.locator("#reason").fill("Reviewed synthetic document");
  await page.locator("input[name=attest]").check();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("link", { name: /Manage publication/ }).click();
  const id = page.url().match(/places\/(\d+)\/publication/)[1];
  expect((await page.request.get(`/places/${id}`)).status()).toBe(404);
  await page.locator("#reason").fill("Ready for discovery");
  await page.getByRole("button", { name: "Publish branch" }).click();
  await page.goto(`/places/${id}`);
  await expect(page.getByText("Branch ownership verified")).toBeVisible();
});

test("emergency hours, independent confirmation and guest search without GPS", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Uses synthetic emergency fixtures");
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto(`/admin/places/${process.env.MAP_EXISTING_PLACE_ID}/availability`);
  await page.getByLabel("Monday").fill("20:00-03:00");
  await page.getByLabel("Special hours and closures").fill("2026-12-25 closed");
  await page.getByLabel("Branch provides emergency care").check();
  await page.getByLabel("Cats").check();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.locator(".capacity")).toContainText("Unknown");
  await page.getByRole("button", { name: "Accepting emergencies" }).click();
  await expect(page.locator(".confirmed")).toContainText("Available");
  await page.getByRole("button", { name: "Sign out" }).click();

  await page.setViewportSize({ width: 360, height: 800 });
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (_, reject) => reject({ code: 1 });
  });
  await page.goto("/find-care");
  await page.getByRole("link", { name: "Emergency", exact: true }).click();
  await page.getByRole("button", { name: "Use my location" }).click();
  await expect(page.getByRole("status")).toContainText("Location unavailable");
  await page.locator("#animal").selectOption("cat");
  await page.getByLabel("Area or landmark").fill("Maple");
  await page.getByRole("button", { name: "Find area" }).click();
  await page.getByRole("button", { name: /Maple Square/ }).click();
  await expect(page.locator(".urgent-contact .confirmed")).toBeVisible();
  await expect(page.getByRole("link", { name: /Call / })).toHaveAttribute("href", "tel:+923001234567");
  await expect(page.getByRole("link", { name: "Directions" })).toHaveAttribute("href", /destination=31.1906,74.4604/);
  await page.getByRole("button", { name: "Search within 10 km" }).click();
  await expect(page.locator("#contacts h2")).toContainText("Within 10 km · Cats");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.locator(".confirmed").evaluate(node => node.dataset.expires = "1");
  await expect(page.locator('[data-group="Unknown"]')).toContainText("Emergency · Unknown");
  await expect(page.locator("#no-confirmed")).toBeVisible();
  await page.goto(`/places/${process.env.MAP_EXISTING_PLACE_ID}`);
  await expect(page.locator(".confirmed")).toBeVisible();
  await page.context().setOffline(true);
  await expect(page.locator(".connection-note")).toContainText("Offline");
  await expect(page.locator(".capacity")).toContainText("Unknown");
  await page.context().setOffline(false);
  await expect(page.locator(".connection-note")).toContainText("Refresh");
  await expect(page.locator(".confirmed")).toHaveCount(0);
});

test("guest GPS search widens only on request", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires local emergency fixtures");
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = ok => ok({ coords: {latitude: 30.1, longitude: 73.2} });
  });
  await page.goto("/emergency");
  await page.locator("#urgent-gps").click();
  await expect(page.locator("#no-confirmed")).toBeVisible();
  await expect(page.locator("#contacts h2")).toContainText("Within 5 km");
  expect(page.url()).not.toContain("30.1");
  await page.getByRole("button", { name: "Search within 10 km" }).click();
  await page.getByRole("button", { name: "Search within 20 km" }).click();
  await expect(page.locator("#contacts h2")).toContainText("Within 20 km");
});

test("admin offers two times and an owner books, moves and cancels on mobile", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires synthetic appointment data");
  const id = process.env.MAP_EXISTING_PLACE_ID;
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto(`/admin/places/${id}/bookings`);
  await page.getByLabel("Booking method").selectOption("internal");
  await page.getByRole("button", { name: "Save booking method" }).click();
  const date = new Date(Date.now() + 172800000).toISOString().slice(0, 10);
  for (const time of ["10:00", "11:00"]) {
    await page.locator("#local-start").fill(`${date}T${time}`);
    await page.getByRole("button", { name: "Save time" }).click();
  }
  await expect(page.getByText("0 / 1 reserved")).toHaveCount(2);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(`/places/${id}`);
  await expect(page.getByRole("link", { name: "Sign in to book" })).toBeVisible();
  await page.goto("/account/register");
  await page.getByLabel("Username").fill("appointment_fixture");
  await page.getByLabel("Password", { exact: true }).fill("appointment-fixture-pass");
  await page.getByLabel("Confirm password").fill("appointment-fixture-pass");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.goto(`/places/${id}`);
  await page.getByRole("link", { name: "Choose a time" }).click();
  await page.getByRole("radio", { name: /10:00/ }).check();
  await page.getByRole("button", { name: "Confirm appointment" }).click();
  await expect(page.locator(".status")).toHaveText("Confirmed");
  await page.getByText("Reschedule", { exact: true }).click();
  await page.getByRole("radio", { name: /11:00/ }).check();
  await page.getByRole("button", { name: "Change appointment time" }).click();
  await expect(page.locator(".booking-record").last()).toContainText("11:00");
  await page.getByText("Cancel appointment", { exact: true }).click();
  await page.getByRole("button", { name: "Confirm cancellation" }).click();
  await expect(page.locator(".status")).toHaveText("Cancelled");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole("link", { name: /My appointments/ }).click();
  await expect(page.locator(".status")).toHaveText("Cancelled");
});

test("connected request stays pending until delayed clinic confirmation", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Uses the local clinic double");
  const id = process.env.MAP_EXISTING_PLACE_ID;
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto(`/admin/places/${id}/bookings`);
  await page.getByLabel("Booking method").selectOption("connected");
  await page.getByRole("button", { name: "Save booking method" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/account/register");
  await page.getByLabel("Username").fill("connected_fixture");
  await page.getByLabel("Password", { exact: true }).fill("connected-fixture-pass");
  await page.getByLabel("Confirm password").fill("connected-fixture-pass");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.goto(`/places/${id}/book`);
  await page.getByRole("radio").check();
  await page.getByRole("button", { name: "Request appointment" }).click();
  await expect(page.locator(".status")).toHaveText("Pending");
  await expect(page.locator(".booking-record")).toHaveCount(2);
  await page.getByRole("button", { name: "Check clinic status" }).click();
  await expect(page.locator(".status")).toHaveText("Confirmed");
  await expect(page.locator(".booking-record")).toHaveCount(3);
});

test("private visit review, public rating, moderation and appeal", async ({ page, browser }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Uses a synthetic completed appointment");
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/account/login");
  await page.getByLabel("Username").fill("visit_fixture");
  await page.getByLabel("Password").fill(process.env.MAP_VISIT_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Appointments", exact: true }).click();
  await page.getByRole("link", { name: /Details/ }).click();
  await page.getByRole("link", { name: "Review this visit" }).click();
  await page.getByRole("radio", { name: "4 stars" }).check();
  await page.getByLabel("Your experience").fill("Clear directions and a short wait.");
  await page.getByRole("button", { name: "Publish review" }).click();
  await expect(page.getByRole("button", { name: "Save changes" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  const authorURL = page.url();
  await page.getByRole("link", { name: /View branch reviews/ }).click();
  await expect(page.locator(".visit-score")).toContainText("4.0");
  await expect(page.locator("#visitor-reviews")).not.toContainText("visit_fixture");
  const publicURL = page.url();
  const admin = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  try {
    await admin.goto(new URL("/admin/login", publicURL).href);
    await admin.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
    await admin.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
    await admin.getByRole("button", { name: "Sign in" }).click();
    await admin.getByRole("link", { name: "Visit feedback" }).click();
    await admin.getByRole("link", { name: /All visit reviews/ }).click();
    await admin.getByRole("link", { name: "Inspect feedback" }).click();
    await admin.getByLabel("Reason for decision").fill("Please clarify your feedback.");
    await admin.getByRole("button", { name: "Hide review" }).click();
    await expect(admin.getByRole("button", { name: "Restore review" })).toBeVisible();
    await page.reload();
    await expect(page.locator("#visitor-reviews")).toContainText("No reviews yet");
    await page.goto(authorURL);
    await page.getByText("Appeal decision").click();
    await page.locator("#appeal").fill("This was my own experience.");
    await page.getByRole("button", { name: "Send appeal" }).click();
    await expect(page.getByText("Appeal pending")).toBeVisible();
    await admin.reload();
    await expect(admin.getByText("This was my own experience.")).toBeVisible();
    await admin.getByLabel("Reason for decision").fill("Appeal accepted.");
    await admin.getByRole("button", { name: "Restore review" }).click();
    await expect(admin.getByRole("button", { name: "Hide review" })).toBeVisible();
    await page.goto(publicURL);
    await expect(page.locator(".visit-score")).toContainText("4.0");
    await expect(page.locator("#visitor-reviews")).not.toContainText("my own experience");
    await page.goto("/account");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.goto("/account/login");
    await page.getByLabel("Username").fill("response_fixture");
    await page.getByLabel("Password").fill(process.env.MAP_VISIT_PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.goto(publicURL);
    await page.getByRole("link", { name: /Manage branch responses/ }).click();
    await expect(page.locator("main")).not.toContainText("visit_fixture");
    await page.getByLabel("Public branch response").fill("Thank you for your feedback.");
    await page.getByRole("button", { name: "Post response" }).click();
    await expect(page.getByRole("button", { name: "Update response" })).toBeVisible();
    await page.goto(publicURL);
    await expect(page.locator(".visit-response")).toContainText("Thank you for your feedback.");
    await expect(page.locator("#visitor-reviews")).not.toContainText("response_fixture");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  } finally {
    await admin.close();
  }
});

test("verified outline is opt-in and removed on keyboard dismissal", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  const id = process.env.MAP_EXISTING_PLACE_ID;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto(`/admin/places/${id}/arrival`);
  await page.getByLabel("Entrance").fill("Blue gate");
  await page.getByLabel("Parking").fill("West lot");
  await page.getByLabel("Building outline").fill(JSON.stringify([
    [74.4602,31.1904],[74.4606,31.1904],[74.4606,31.1908],[74.4602,31.1908],[74.4602,31.1904],
  ]));
  await page.getByLabel("Private evidence reference").fill("private test survey");
  await page.getByLabel(/independently verified/).check();
  await page.getByText("Verify arrival guidance", { exact: true }).click();
  await expect(page.locator(".flash")).toContainText("updated");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto(origin);
  const pin = page.getByRole("button", { name: "Open Sample" });
  await expect(pin).toBeVisible();
  await page.evaluate(() => {
    const proto = window.maplibregl.Map.prototype;
    const move = proto.easeTo;
    proto.easeTo = function (opts, ...args) {
      window.lastCamera = opts.duration;
      window.testMap = this;
      return move.call(this, opts, ...args);
    };
  });
  await page.locator('[data-map-mode="3d"]').press("Enter");
  await expect(page.locator("#map-capability")).toContainText("Tilt only");
  expect(await page.evaluate(() => window.lastCamera)).toBe(0);
  await pin.press("Enter");
  await expect(page.locator(".arrival-summary")).toContainText("Blue gate");
  await expect(page.locator(".arrival-summary")).toContainText("West lot");
  expect(await page.evaluate(() => !!window.testMap.getLayer("arrival-border"))).toBe(false);
  const highlight = page.getByRole("button", { name: "Highlight building" });
  await highlight.press("Enter");
  await expect(page.locator(".arrival-toggle")).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => !!window.testMap.getLayer("arrival-border"))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(page.locator(".maplibregl-popup")).toHaveCount(0);
  await expect(pin).toBeFocused();
  expect(await page.evaluate(() => !!window.testMap.getSource("arrival-outline"))).toBe(false);
  await page.goto(`/places/${id}`);
  await expect(page.locator(".arrival-notes")).toContainText("West lot");
  await expect(page.locator("body")).not.toContainText("private test survey");
});

test("320px power saving, attribution, pin fallback and offline recovery", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  await page.setViewportSize({ width: 320, height: 650 });
  await page.addInitScript(() => Object.defineProperty(navigator, "deviceMemory", { value: 2 }));
  await page.route("**/api/places/*/arrival", route => route.fulfill({ json: {
    id: Number(process.env.MAP_EXISTING_PLACE_ID), name: "Sample", lat: 31.1906, lng: 74.4604, guide: null,
  } }));
  await page.goto(origin);
  const pin = page.locator(".place-marker").first();
  await expect(pin).toBeVisible();
  await expect(page.locator("#map-capability")).toContainText("2D only");
  await expect(page.locator('[data-map-mode="3d"]')).toBeDisabled();
  await expect(page.locator('[data-map-mode="2d"]')).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".map-attribution")).toBeInViewport();
  const boxes = await Promise.all([".map-controls", "#search-view", ".maplibregl-ctrl-top-right .maplibregl-ctrl-group"]
    .map(name => page.locator(name).first().boundingBox()));
  expect(boxes[0].x + boxes[0].width).toBeLessThanOrEqual(boxes[1].x);
  expect(boxes[1].x + boxes[1].width).toBeLessThanOrEqual(boxes[2].x);
  await pin.press("Enter");
  await expect(page.locator(".arrival-summary")).toContainText("Pin only");
  await expect(page.locator(".arrival-toggle")).toHaveCount(0);
  await page.context().setOffline(true);
  await expect(page.locator("#network-status")).toBeInViewport();
  await page.context().setOffline(false);
  await expect(page.locator("#network-status")).toBeHidden();
  await expect(page.locator("#results")).toContainText("Sample");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test("missing imagery preserves the directory and install audit checks local storage", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  await page.route("**/style.json*", route => route.abort());
  await page.goto(origin);
  await expect(page.locator("#map-message")).toContainText("imagery unavailable");
  await page.locator('[data-view="list"]').click();
  await expect(page.locator("#results")).toContainText("Sample");
  const session = await page.context().newCDPSession(page);
  const audit = await session.send("Page.getInstallabilityErrors");
  console.log("Install checks", audit.installabilityErrors.map(item => item.errorId));
  expect(await page.evaluate(async () => ({
    worker: (await navigator.serviceWorker.getRegistrations()).length,
    stores: await caches.keys(),
  }))).toEqual({ worker: 0, stores: [] });
});

test("WebGL initialization failure keeps keyboard list actions usable", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      return type.includes("webgl") ? null : original.call(this, type, ...args);
    };
  });
  await page.goto(origin);
  await expect(page.locator("#map-message")).toContainText("WebGL map unavailable");
  await page.locator('[data-view="list"]').press("Enter");
  await expect(page.locator("#results")).toContainText("Sample");
  await expect(page.locator("#results a[href^='tel:']").first()).toBeVisible();
  await expect(page.locator("#results").getByText("Show on map")).toHaveCount(0);
});

test("sandbox placement, private event retries and mobile business dashboard", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1", "Requires an isolated sandbox business");
  test.setTimeout(60000);
  const id = process.env.MAP_EXISTING_PLACE_ID;
  const business = process.env.MAP_BUSINESS_ID;
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
  await page.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.goto(`/admin/businesses/${business}/plan`);
  await page.getByRole("button", { name: "Simulate 30 days of Plus" }).click();
  await page.getByLabel("Public branch").selectOption(id);
  await page.getByRole("button", { name: "Save placement" }).click();
  await expect(page.getByText(/No payment was taken/)).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();

  const events = [];
  let retryKey;
  await page.route("**/api/metrics", async route => {
    const batch = route.request().postDataJSON();
    events.push(...batch);
    if (!retryKey && batch.some(e => e.source === "sponsored")) {
      retryKey = batch.find(e => e.source === "sponsored").id;
      return route.abort("failed");
    }
    return route.continue();
  });
  await page.goto(origin + "&view=list");
  const paid = page.locator("#sponsored-placement");
  await paid.scrollIntoViewIfNeeded();
  await expect(paid).toContainText("Sponsored");
  await expect(page.locator("#results .place-card")).toHaveCount(1);
  await expect(page.locator("#results")).not.toContainText("Sponsored");
  await expect.poll(() => events.filter(e => e.id === retryKey).length).toBe(2);
  await paid.getByRole("link", { name: /Details/ }).click();
  await expect(page.locator("h1")).toHaveText("Sample");
  await expect.poll(() => events.some(e => e.kind === "profile")).toBe(true);
  await page.evaluate(() => document.querySelector(".detail-actions").addEventListener(
    "click", e => e.preventDefault(), true
  ));
  for (const name of ["Call", "WhatsApp", "Directions"]) {
    await page.getByRole("link", { name, exact: true }).click();
  }
  await expect.poll(() => events.filter(e => e.source === "profile").length).toBeGreaterThanOrEqual(4);
  for (const event of events) {
    expect(Object.keys(event).sort()).toEqual(["id", "kind", "place_id", "source"]);
  }
  await page.goto("/emergency");
  await expect(page.locator("#sponsored-placement, script[data-metrics-url]")).toHaveCount(0);
  await page.goto("/account/login");
  await page.getByLabel("Username").fill("response_fixture");
  await page.getByLabel("Password").fill(process.env.MAP_VISIT_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: /Business portal/ }).click();
  await page.getByRole("link", { name: "Business analytics" }).click();
  await page.getByRole("link", { name: "30 days" }).click();
  await expect(page.locator('[data-metric="impression"] small')).toContainText("1 from sponsored cards");
  await page.setViewportSize({ width: 360, height: 800 });
  await page.locator(".metric-branch a").click();
  await expect(page.getByText(/Branch analytics/)).toBeVisible();
  await expect(page.locator(".profile-chart span")).toHaveCount(30);
  for (const kind of ["call", "whatsapp", "directions", "profile"]) {
    await expect(page.locator(`[data-metric="${kind}"] strong`)).not.toHaveText("0");
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("phrase preview supports RTL, editable filters and local ambiguity checks", async ({ page }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  page.on("pageerror", error => { throw error; });
  const lookups = [];
  await page.route("**/api/geocode*", route => {
    lookups.push(new URL(route.request().url()).searchParams.get("q"));
    return route.fulfill({ json: { results: [{ label: "Lahore", lat: 31.1906, lng: 74.4604 }] } });
  });
  for (const width of [1280, 360]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/find-care?view=list");
    await page.locator("#guided-search summary").click();
    const input = page.locator("#phrase-form input[name=query]");
    await input.fill("billi kutta");
    await page.getByText("Preview filters").click();
    await expect(page.locator("#phrase-status")).toContainText("Multiple matches");
    await input.fill("بلی کا معائنہ لاہور");
    await expect(input).toHaveCSS("direction", "rtl");
    await page.getByText("Preview filters").click();
    await expect(page.locator("#phrase-preview select[name=animal]")).toHaveValue("cat");
    await expect(page.locator("#phrase-preview input[value=exam]")).toBeChecked();
    await page.locator("#phrase-preview select[name=animal]").selectOption("dog");
    await page.locator("#phrase-preview input[value=exam]").uncheck();
    await page.locator("#phrase-preview input[value=groom]").check();
    await page.getByText("Apply filters").click();
    await expect(page.locator("#species-filter")).toHaveValue("dog");
    await expect(page.locator(".place-card").first()).toBeVisible();
    await page.locator("#nearby-sort").selectOption("hours");
    await expect(page.locator("#search-status")).toContainText("Call to confirm");
    expect(page.url()).toContain("sort=hours");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  expect(lookups).toEqual(["Lahore", "Lahore"]);
});

test("mobile posting, desktop moderation and resolution hide the notice", async ({ page, browser }) => {
  test.skip(process.env.MAP_BROWSER_FIXTURES !== "1");
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/account/register");
  await page.getByLabel("Username").fill("finder_fixture");
  await page.getByLabel("Password", { exact: true }).fill("finder-fixture-pass");
  await page.getByLabel("Confirm password").fill("finder-fixture-pass");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL("**/account");
  await page.goto("/find-care?view=list");
  await page.getByRole("link", { name: "Lost & Found" }).click();
  await page.getByText("Post a notice").click();
  await page.getByLabel("Notice type").selectOption("Found");
  await page.getByRole("combobox", { name: "Animal", exact: true }).selectOption("Rabbit");
  await page.getByLabel("Colour").selectOption("White");
  await page.getByLabel("General area").selectOption("Multan");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByText("Submit for review").click();
  await expect(page.locator(".flash")).toContainText("Sent for review");
  const admin = await browser.newPage();
  const base = new URL(page.url()).origin;
  try {
    await admin.goto(base + "/admin/login");
    await admin.getByLabel("Username").fill(process.env.MAP_ADMIN_USERNAME);
    await admin.getByLabel("Password").fill(process.env.MAP_ADMIN_PASSWORD);
    await admin.getByRole("button", { name: "Sign in" }).click();
    await admin.getByRole("link", { name: "Lost & Found" }).click();
    await admin.getByRole("button", { name: "Approve" }).click();
    await expect(admin.locator(".flash")).toContainText("approved");
    await page.reload();
    await expect(page.locator("article")).toContainText("White Rabbit");
    await page.getByText("Mark resolved").click();
    await expect(page.locator(".flash")).toContainText("resolved");
    await expect(page.locator("article")).toHaveCount(0);
  } finally {
    await admin.close();
  }
});
