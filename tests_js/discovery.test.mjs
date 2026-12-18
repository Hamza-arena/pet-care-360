import test from "node:test";
import assert from "node:assert/strict";
import { groupPins } from "../app/static/js/discovery.js";
import { nearbyQuery, parseBounds, setOrigin, stateFromUrl, stateToUrl } from "../app/static/js/find_care_state.js";

test("nearby hours order survives reload and stays out of viewport search", () => {
  const state = stateFromUrl("?lat=31&lng=74&sort=hours");
  assert.equal(nearbyQuery(state).get("sort"), "hours");
  assert.equal(stateFromUrl(stateToUrl(state)).sort, "hours");
  assert.equal(stateFromUrl("?sort=paid").sort, "distance");
  state.bounds = parseBounds([74, 30, 75, 31]);
  assert.equal(stateToUrl(state).includes("sort="), false);
});

test("service and species filters round trip and keep repeated parameters", () => {
  const state = stateFromUrl("?lat=31&lng=74&category=health&species=cat&service=exam&service=lab&service=lab");
  assert.deepEqual(stateFromUrl(stateToUrl(state)), state);
  const query = nearbyQuery(state);
  assert.equal(query.get("category"), "health");
  assert.equal(query.get("species"), "cat");
  assert.deepEqual(query.getAll("service"), ["exam", "lab"]);
});

test("owner defaults apply to new searches while explicit map and radius survive reload", () => {
  const defaults = { radius: 20, listView: true };
  const initial = stateFromUrl("/find-care", defaults);
  assert.equal(initial.radius, 20);
  assert.equal(initial.listView, true);
  assert.equal(initial.lat, null);
  const updated = { ...initial, radius: 5, listView: false };
  const url = stateToUrl(updated, "http://localhost/find-care", defaults);
  assert.equal(url, "/find-care?radius=5&view=map");
  assert.deepEqual(stateFromUrl(url, defaults), updated);
});

test("missing or partial origins do not search the Gulf of Guinea", () => {
  for (const url of ["/find-care", "?lat=&lng=1", "?lat=3", "?lat=0&lng= "]) {
    const state = stateFromUrl(url);
    assert.equal(state.lat, null);
    assert.doesNotMatch(stateToUrl(state), /lat=/);
  }
  assert.equal(stateFromUrl("?lat=0&lng=0").lat, 0);
});

test("map bounds round trip without GPS and reset on pin selection", () => {
  const state = stateFromUrl("?bounds=74,30,75,31&view=list&offset=100&type=vet&lat=2&lng=3");
  assert.equal(state.lat, null);
  assert.deepEqual(stateFromUrl(stateToUrl(state)), state);
  assert.equal(setOrigin(state, 3, 4).bounds, null);
  for (const invalid of [[1,2,4,3], [0,1,0,3], [1,3,2,1], [0,0,1,NaN]]) {
    assert.equal(parseBounds(invalid), null);
  }
});

test("clusters count every loaded pin once and split at higher zoom", () => {
  const pins = [0, 1, 1, 60].map((lng, id) => ({ lng, lat: 0, id }));
  const sizes = scale => groupPins(pins, ([x,y]) => ({ x: x * scale, y }))
    .map(group => group.places.length);
  assert.deepEqual(sizes(1), [3,1]);
  assert.deepEqual(sizes(50), [1,2,1]);
});
