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
  return { ...state, lat: Number(lat), lng: Number(lng), error: "" };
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

export function stateFromUrl(urlLike) {
  const url = new URL(urlLike, "http://localhost/");
  const lat = Number(url.searchParams.get("lat"));
  const lng = Number(url.searchParams.get("lng"));
  const radius = Number(url.searchParams.get("radius"));
  const hasOrigin = isFiniteCoordinate(lat, -90, 90) && isFiniteCoordinate(lng, -180, 180);
  return createInitialState({
    lat: hasOrigin ? roundCoordinate(lat) : null,
    lng: hasOrigin ? roundCoordinate(lng) : null,
    radius: ALLOWED_RADII_KM.includes(radius) ? radius : DEFAULT_RADIUS_KM,
    type: url.searchParams.get("type") || "",
  });
}

export function stateToUrl(state, baseUrl) {
  const url = new URL(baseUrl || "http://localhost/find-care");
  url.search = "";
  if (isFiniteCoordinate(state.lat, -90, 90) && isFiniteCoordinate(state.lng, -180, 180)) {
    url.searchParams.set("lat", String(roundCoordinate(state.lat)));
    url.searchParams.set("lng", String(roundCoordinate(state.lng)));
  }
  if (ALLOWED_RADII_KM.includes(Number(state.radius))) url.searchParams.set("radius", String(state.radius));
  if (state.type) url.searchParams.set("type", state.type);
  return `${url.pathname}${url.search}${url.hash}`;
}

export function nearbyQuery(state) {
  const query = new URLSearchParams({
    lat: String(roundCoordinate(state.lat)),
    lng: String(roundCoordinate(state.lng)),
    radius_km: String(state.radius),
  });
  if (state.type) query.set("type", state.type);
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
