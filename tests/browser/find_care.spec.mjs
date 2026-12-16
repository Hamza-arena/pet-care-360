import { expect, test } from "@playwright/test";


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
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.locator("#area-search")).toHaveValue("Johar Town, Lahore");
  await expect(page.locator(".search-marker")).toHaveCount(1);
  await page.getByRole("button", { name: "10 km" }).click();
  await expect(page.getByRole("button", { name: "10 km" })).toHaveClass(/is-selected/);
  await expect(page).toHaveURL(/radius=10/);
  await page.reload();
  await expect(page.getByRole("button", { name: "10 km" })).toHaveClass(/is-selected/);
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
});
