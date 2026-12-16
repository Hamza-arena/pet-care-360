import assert from "node:assert/strict";
import test from "node:test";

import {
  clearState,
  createInitialState,
  createRequestCoordinator,
  nearbyQuery,
  nextRadius,
  setOrigin,
  setRadius,
  setType,
  stateFromUrl,
  stateToUrl,
  visibleResults,
} from "../app/static/js/find_care_state.js";
import { applyRadiusSelection, bindRadiusButtons, createPlaceCard } from "../app/static/js/find_care_render.js";
import { coordinateInputSync, parseCoordinatePair } from "../app/static/js/place_picker_state.js";


test("type and radius changes update state", () => {
  let state = createInitialState();
  state = setType(state, "vet_clinic");
  state = setRadius(state, 10);
  assert.equal(state.type, "vet_clinic");
  assert.equal(state.radius, 10);
});


test("clear resets origin, filters, results, loading, map mode, and area search", () => {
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
    showAll: false,
    originSource: null,
    searchQuery: "",
    searchMatches: [],
    searchLoading: false,
    searchError: "",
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
    this.listeners = {};
    this.classList = { values: new Set(), toggle: (name, enabled) => enabled ? this.classList.values.add(name) : this.classList.values.delete(name), contains: (name) => this.classList.values.has(name) };
  }
  append(...children) { this.children.push(...children); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  dispatch(name) { this.listeners[name]?.(); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
}


const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };


test("place card renders malicious place names as text, never HTML", () => {
  const malicious = "<script>alert(1)</script>";
  const card = createPlaceCard(fakeDocument, {
    id: 1,
    name: malicious,
    type: "horse_care",
    type_label: "Horse Care",
    distance_km: 1,
  });
  assert.equal(card.children[0].textContent, malicious);
  assert.match(card.children[1].textContent, /^Horse Care /);
  assert.doesNotMatch(card.children[1].textContent, /horse_care/);
  assert.equal(Object.prototype.hasOwnProperty.call(card, "innerHTML"), false);
});


test("radius active state changes on click", () => {
  const buttons = [5, 10, 20].map((radius) => {
    const button = new FakeElement("button");
    button.dataset.radius = String(radius);
    return button;
  });
  const document = { querySelectorAll: () => buttons };
  let selected = 5;
  bindRadiusButtons(document, (radius) => {
    selected = radius;
    applyRadiusSelection(document, selected);
  });
  buttons[1].dispatch("click");
  assert.equal(selected, 10);
  assert.equal(buttons[1].classList.contains("is-selected"), true);
  assert.equal(buttons[0].classList.contains("is-selected"), false);
});


test("radius active state is restored from URL", () => {
  const buttons = [5, 10, 20].map((radius) => {
    const button = new FakeElement("button");
    button.dataset.radius = String(radius);
    return button;
  });
  const document = { querySelectorAll: () => buttons };
  const restored = stateFromUrl("https://example.test/find-care?radius=20");
  applyRadiusSelection(document, restored.radius);
  assert.equal(buttons[2].classList.contains("is-selected"), true);
  assert.equal(buttons[0].classList.contains("is-selected"), false);
});


test("results highlight three first and radius suggestions advance only to the next allowed radius", () => {
  const results = [{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }];
  assert.deepEqual(visibleResults(results, false, 3).map((item) => item.id), [1, 2, 3]);
  assert.deepEqual(visibleResults(results, true, 3).map((item) => item.id), [1, 2, 3, 4]);
  assert.equal(nextRadius(5), 10);
  assert.equal(nextRadius(10), 20);
  assert.equal(nextRadius(20), null);
});


test("coordinate input sync accepts padded decimals and preserves invalid or incomplete input", () => {
  const valid = coordinateInputSync("31.19060", "74.46040");
  assert.deepEqual(valid.coordinates, { lat: 31.1906, lng: 74.4604 });
  assert.equal(valid.latitude, "31.190600");
  assert.equal(valid.longitude, "74.460400");
  assert.deepEqual(parseCoordinatePair("31,19060", "74,46040"), { lat: 31.1906, lng: 74.4604 });
  assert.equal(coordinateInputSync("", "74.46040"), null);
  assert.equal(coordinateInputSync("not-a-number", "74.46040"), null);
  assert.equal(coordinateInputSync("91", "74.46040"), null);
});
