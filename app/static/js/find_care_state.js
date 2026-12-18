export const DEFAULT_RADIUS_KM = 5;
export const ALLOWED_RADII_KM = Object.freeze([5, 10, 20]);

export function nextRadius(radius) {
  const index = ALLOWED_RADII_KM.indexOf(Number(radius));
  return index >= 0 ? ALLOWED_RADII_KM[index + 1] ?? null : null;
}

export function visibleResults(results, showAll, highlightCount = 3) {
  return showAll ? results : results.slice(0, Math.max(1, highlightCount));
}

export function isFiniteCoordinate(value, min, max) {
  if (value == null || String(value).trim() === "") return false;
  const number = Number(value);
  return Number.isFinite(number) && number >= min && number <= max;
}

export function roundCoordinate(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  return Math.round(number * 1000) / 1000;
}

export function createInitialState(overrides = {}) {
  return {
    lat: null,
    lng: null,
    radius: DEFAULT_RADIUS_KM,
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
    ...overrides,
  };
}

export function setOrigin(state, lat, lng) {
  if (!isFiniteCoordinate(lat, -90, 90) || !isFiniteCoordinate(lng, -180, 180)) {
    return { ...state, lat: null, lng: null };
  }
  return { ...state, bounds: null, lat: Number(lat), lng: Number(lng), error: "" };
}

export function parseBounds(values) {
  if (!values || values.length !== 4) return null;
  if (!values.every((v, i) => i % 2 ? isFiniteCoordinate(v, -90, 90) : isFiniteCoordinate(v, -180, 180))) return null;
  const [west, south, east, north] = values.map(v => Number(Number(v).toFixed(6)));
  if (west >= east || south >= north || east - west > 2 || north - south > 2) return null;
  return { west, south, east, north };
}

export function setRadius(state, radius) {
  const number = Number(radius);
  return {
    ...state,
    radius: ALLOWED_RADII_KM.includes(number) ? number : DEFAULT_RADIUS_KM,
  };
}

export function setType(state, type) {
  return { ...state, type: typeof type === "string" ? type : "" };
}

export function clearState() {
  return createInitialState();
}

export function stateFromUrl(urlLike, defaults = {}) {
  const url = new URL(urlLike, "http://localhost/");
  const lat = url.searchParams.get("lat");
  const lng = url.searchParams.get("lng");
  const bounds = parseBounds(url.searchParams.get("bounds")?.split(","));
  const offset = Number(url.searchParams.get("offset"));
  const radius = Number(url.searchParams.get("radius"));
  const hasOrigin = !bounds && isFiniteCoordinate(lat, -90, 90) && isFiniteCoordinate(lng, -180, 180);
  return createInitialState({
    bounds,
    offset: Number.isSafeInteger(offset) && offset > 0 && offset % 100 === 0 ? offset : 0,
    listView: url.searchParams.has("view") ? url.searchParams.get("view") === "list" : Boolean(defaults.listView),
    category: url.searchParams.get("category") || "",
    sort: url.searchParams.get("sort") === "hours" ? "hours" : "distance",
    species: url.searchParams.get("species") || "",
    services: [...new Set(url.searchParams.getAll("service"))],
    lat: hasOrigin ? roundCoordinate(lat) : null,
    lng: hasOrigin ? roundCoordinate(lng) : null,
    radius: ALLOWED_RADII_KM.includes(radius) ? radius :
      ALLOWED_RADII_KM.includes(defaults.radius) ? defaults.radius : DEFAULT_RADIUS_KM,
    type: url.searchParams.get("type") || "",
  });
}

export function appendFilters(query, state) {
  if (!state.bounds && state.sort === "hours") query.set("sort", "hours");
  if (state.type) query.set("type", state.type);
  if (state.category) query.set("category", state.category);
  if (state.species) query.set("species", state.species);
  for (const service of state.services || []) query.append("service", service);
}

export function stateToUrl(state, baseUrl, defaults = {}) {
  const url = new URL(baseUrl || "http://localhost/find-care");
  url.search = "";
  if (state.bounds) {
    const { west, south, east, north } = state.bounds;
    url.searchParams.set("bounds", [west, south, east, north].join(","));
  } else if (isFiniteCoordinate(state.lat, -90, 90) && isFiniteCoordinate(state.lng, -180, 180)) {
    url.searchParams.set("lat", String(roundCoordinate(state.lat)));
    url.searchParams.set("lng", String(roundCoordinate(state.lng)));
  }
  if (!state.bounds && ALLOWED_RADII_KM.includes(Number(state.radius))) url.searchParams.set("radius", String(state.radius));
  appendFilters(url.searchParams, state);
  if (state.offset) url.searchParams.set("offset", String(state.offset));
  if (state.listView) url.searchParams.set("view", "list");
  else if (defaults.listView) url.searchParams.set("view", "map");
  return `${url.pathname}${url.search}${url.hash}`;
}

export function nearbyQuery(state) {
  const query = new URLSearchParams({
    lat: String(roundCoordinate(state.lat)),
    lng: String(roundCoordinate(state.lng)),
    radius_km: String(state.radius),
  });
  appendFilters(query, state);
  return query;
}

export function createRequestCoordinator() {
  let active = null;
  let sequence = 0;
  return {
    start() {
      if (active) active.controller.abort();
      const controller = new AbortController();
      const token = ++sequence;
      active = { controller, token };
      return {
        signal: controller.signal,
        isCurrent: () => active && active.token === token,
        finish: () => {
          if (active && active.token === token) active = null;
        },
      };
    },
    cancel() {
      sequence += 1;
      if (active) active.controller.abort();
      active = null;
    },
  };
}
