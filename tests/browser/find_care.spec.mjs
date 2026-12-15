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
      results: [{ id: 1, name: "Smoke Clinic", type: "vet_clinic", lat: 31.52, lng: 74.36, distance_km: 1.2, address: "Test", phone: null, bookable: false, clinic_url: "/places/1" }],
    }),
  }));
  await page.goto("/find-care?lat=31.520&lng=74.360&radius=5");
  await page.getByRole("button", { name: "Vet Clinic" }).click();
  await expect(page.locator(".place-card")).toHaveCount(1);
  await expect(page.locator(".place-marker")).toHaveCount(1);
  await page.getByRole("button", { name: "Clear" }).click();
  await expect(page.locator(".place-marker")).toHaveCount(0);
  await expect(page).toHaveURL(/\/find-care$/);
});
