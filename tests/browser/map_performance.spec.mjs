import { test, expect } from "@playwright/test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const results = Array.from({ length: 40 }, (_, index) => ({
  id: index + 1, name: "Practice " + index, type: "vet_clinic", type_label: "Vet Clinic",
  lat: 31.18 + (index % 5) * .005, lng: 74.44 + Math.floor(index / 5) * .005,
  address: "Test street", distance_km: 2, clinic_url: "/places/" + (index + 1),
}));

// Run separately from functional tests to avoid sharing the renderer with other pages.
if (process.env.MAP_BENCHMARK === "1" && process.env.MAP_BROWSER_FIXTURES === "1") {
  for (const [width, height] of [[1366, 768], [360, 800]]) {
    test("40 results at width " + width, async ({ browser, baseURL }) => {
      test.setTimeout(120000);
      const trials = [];
      for (let trial = 0; trial < 3; trial++) {
        const page = await browser.newPage({ baseURL, viewport: { width, height }, hasTouch: width < 500 });
        try {
          for (const asset of ["maplibre-gl.js", "maplibre-gl.css"]) {
            await page.route("https://unpkg.com/maplibre-gl@4.7.1/dist/" + asset, route =>
              route.fulfill({ path: require.resolve("maplibre-gl/dist/" + asset) }));
          }
          await page.route("**/style.json*", route => route.fulfill({
            json: { version: 8, sources: {}, layers: [{ id: "base", type: "background" }] },
          }));
          await page.route("**/api/places/nearby*", route => route.fulfill({ json: { results, total_count: 40 } }));
          await page.addInitScript(() => {
            const observer = new MutationObserver(() => {
              if (document.querySelector("#results .place-card") &&
                  document.querySelector("#care-map .place-marker, #care-map .place-cluster")) {
                observer.disconnect();
                requestAnimationFrame(() => requestAnimationFrame(() => { window.firstMap = performance.now(); }));
              }
            });
            observer.observe(document, { childList: true, subtree: true });
          });
          await page.goto("/find-care?lat=31.19&lng=74.46&radius=5");
          await page.waitForFunction(() => window.firstMap > 0);
          await page.waitForTimeout(650);
          const measurement = await page.evaluate(async () => {
            const bytes = performance.getEntriesByType("resource").filter(r =>
              r.name.startsWith(location.origin + "/static/")).reduce((n, r) => n + r.decodedBodySize, 0);
            const start = performance.now();
            document.querySelector('[data-map-mode="3d"]').click();
            await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
            return [Math.round(window.firstMap), Math.round(performance.now() - start), bytes];
          });
          trials.push(measurement);
        } finally {
          await page.close();
        }
      }
      const median = trials[0].map((_, i) => trials.map(row => row[i]).sort((a, b) => a - b)[1]);
      console.log(JSON.stringify({ width, trials, median }));
      expect(median[0]).toBeLessThan(3500);
      expect(median[1]).toBeLessThan(500);
      expect(median[2]).toBeLessThan(180000);
    });
  }
}
