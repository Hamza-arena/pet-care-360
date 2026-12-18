import test from "node:test";
import assert from "node:assert/strict";
import { cameraTime, conservePower, matchesSelection } from "../app/static/js/arrival_layer.js";

test("data saver and constrained devices use the flat map", () => {
  assert.equal(conservePower({}), false);
  assert.equal(conservePower({ hardwareConcurrency: 8, deviceMemory: 8 }), false);
  assert.equal(conservePower({ deviceMemory: 2 }), true);
  assert.equal(conservePower({ hardwareConcurrency: 2 }), true);
  assert.equal(conservePower({ connection: { saveData: true } }), true);
});

test("only the same branch at the same pin can receive its outline", () => {
  const place = { id: 7, lat: 31, lng: 74, name: "Vet" };
  assert.equal(matchesSelection(place, { ...place, guide: {} }), true);
  for (const changed of [{ id: 8 }, { lat: 31.001 }, { lng: 73.999 }, { name: "New Vet" }]) {
    assert.equal(matchesSelection(place, { ...place, ...changed }), false);
  }
});

test("camera honours a motion preference that changes after the page loads", t => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "matchMedia");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "matchMedia", original);
    else delete globalThis.matchMedia;
  });
  let reduce = false;
  globalThis.matchMedia = query => ({ matches: query.includes("reduced-motion") && reduce });
  assert.equal(cameraTime(450), 450);
  reduce = true;
  assert.equal(cameraTime(450), 0);
});
