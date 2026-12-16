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
  await page.goto("/find-care?lat=31.520&lng=74.360&radius=5");
  await expect(page.getByRole("button", { name: "5 km" })).toHaveClass(/is-selected/);
  await page.getByRole("button", { name: "Vet Clinic" }).click();
  await expect(page.locator(".place-card")).toHaveCount(1);
  await expect(page.locator(".place-card-meta")).toContainText("Vet Clinic");
  await expect(page.locator(".place-marker")).toHaveCount(1);
  await page.getByRole("button", { name: "10 km" }).click();
  await expect(page.getByRole("button", { name: "10 km" })).toHaveClass(/is-selected/);
  await expect(page).toHaveURL(/radius=10/);
  await page.reload();
  await expect(page.getByRole("button", { name: "10 km" })).toHaveClass(/is-selected/);
  await page.getByRole("button", { name: "Clear" }).click();
  await expect(page.locator(".place-marker")).toHaveCount(0);
  await expect(page).toHaveURL(/\/find-care$/);
});
