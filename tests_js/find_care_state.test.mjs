import assert from "node:assert/strict";
import test from "node:test";

import {
  clearState,
  createInitialState,
  createRequestCoordinator,
  nearbyQuery,
  setOrigin,
  setRadius,
  setType,
  stateFromUrl,
  stateToUrl,
} from "../app/static/js/find_care_state.js";
import { createPlaceCard } from "../app/static/js/find_care_render.js";


test("type and radius changes update state", () => {
  let state = createInitialState();
  state = setType(state, "vet_clinic");
  state = setRadius(state, 10);
  assert.equal(state.type, "vet_clinic");
  assert.equal(state.radius, 10);
});


test("clear resets origin, filters, results, loading, and map mode", () => {
  const state = clearState();
  assert.deepEqual(state, {
    lat: null,
    lng: null,
    radius: 5,
    type: "",
    results: [],
    loading: false,
    error: "",
    mapMode: "2d",
  });
});


test("URL sync mirrors state while rounding coordinates to three decimals", () => {
  let state = setOrigin(createInitialState(), 31.5204567, 74.3587123);
  state = setRadius(state, 20);
  state = setType(state, "grooming");
  const url = stateToUrl(state, "https://example.test/find-care?old=value");
  assert.equal(url, "/find-care?lat=31.52&lng=74.359&radius=20&type=grooming");
  const restored = stateFromUrl(`https://example.test${url}`);
  assert.equal(restored.lat, 31.52);
  assert.equal(restored.lng, 74.359);
  assert.equal(restored.radius, 20);
  assert.equal(restored.type, "grooming");
  const params = nearbyQuery(state);
  assert.equal(params.get("lat"), "31.52");
  assert.equal(params.get("lng"), "74.359");
});


test("starting a request aborts the previous request and cancel invalidates both", () => {
  const requests = createRequestCoordinator();
  const first = requests.start();
  const second = requests.start();
  assert.equal(first.signal.aborted, true);
  assert.equal(first.isCurrent(), false);
  assert.equal(second.isCurrent(), true);
  requests.cancel();
  assert.equal(second.signal.aborted, true);
  assert.equal(second.isCurrent(), null);
});


class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.className = "";
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  addEventListener() {}
  setAttribute(name, value) { this.attributes[name] = String(value); }
}


const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };


test("place card renders malicious place names as text, never HTML", () => {
  const malicious = "<script>alert(1)</script>";
  const card = createPlaceCard(fakeDocument, { id: 1, name: malicious, type: "vet_clinic", distance_km: 1 });
  assert.equal(card.children[0].textContent, malicious);
  assert.equal(Object.prototype.hasOwnProperty.call(card, "innerHTML"), false);
});
