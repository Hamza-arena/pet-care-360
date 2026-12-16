import {
  ALLOWED_RADII_KM,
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
} from "./find_care_state.js";
import {
  createPlaceCard,
  createPlaceMarkerElement,
  createSearchMarkerElement,
  createTypeChip,
  createUserMarkerElement,
  applyRadiusSelection,
  applyTypeSelection,
  bindRadiusButtons,
} from "./find_care_render.js";
import { installStyleImageFallback } from "./maplibre_helpers.js";

const page = document.querySelector(".find-care-page");
if (page) {
  const mapContainer = document.getElementById("care-map");
  const mapMessage = document.getElementById("map-message");
  const searchStatus = document.getElementById("search-status");
  const resultsContainer = document.getElementById("results");
  const typesContainer = document.getElementById("type-chips");
  const typesStatus = document.getElementById("types-status");
  const areaSearchForm = document.getElementById("area-search-form");
  const areaSearchInput = document.getElementById("area-search");
  const areaSearchStatus = document.getElementById("area-search-status");
  const areaSearchResults = document.getElementById("area-search-results");
  const radiusLabel = document.getElementById("radius-label");
  const defaultCenter = [Number(mapContainer.dataset.defaultLng), Number(mapContainer.dataset.defaultLat)];
  const styleUrl = page.dataset.styleUrl || "";
  const apiKey = page.dataset.apiKey || "";
  const highlightCount = Math.max(1, Number(page.dataset.highlightCount || 3));
  const nearbyUrl = page.dataset.nearbyUrl;
  const typesUrl = page.dataset.placeTypesUrl;
  const geocodeUrl = page.dataset.geocodeUrl;

  let state = stateFromUrl(window.location.href);
  let map = null;
  let mapReady = false;
  let buildingsAdded = false;
  let userMarker = null;
  let searchMarker = null;
  let placeMarkers = [];
  let popup = null;
  let debounceTimer = null;
  let typesController = null;
  const nearbyRequests = createRequestCoordinator();
  const geocodeRequests = createRequestCoordinator();

  function setSearchStatus(message, isError = false) {
    searchStatus.textContent = message;
    searchStatus.classList.toggle("status-error", isError);
  }

  function setMapMessage(message) {
    mapMessage.textContent = message;
    mapMessage.hidden = !message;
  }

  function setAreaSearchStatus(message, isError = false) {
    areaSearchStatus.textContent = message;
    areaSearchStatus.classList.toggle("status-error", isError);
  }

  function renderAreaSearchResults(matches = state.searchMatches) {
    areaSearchResults.replaceChildren();
    matches.forEach((match) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "area-search-result";
      button.textContent = match.label;
      button.addEventListener("click", () => selectSearchMatch(match));
      areaSearchResults.append(button);
    });
  }

  function syncUrl() {
    const nextUrl = stateToUrl(state, window.location.href);
    window.history.replaceState({}, "", nextUrl);
  }

  function renderControls() {
    applyRadiusSelection(document, state.radius);
    applyTypeSelection(document, state.type);
    document.querySelectorAll("[data-map-mode]").forEach((button) => {
      const selected = button.dataset.mapMode === state.mapMode;
      button.classList.toggle("is-selected", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    radiusLabel.textContent = `${state.radius} km radius`;
  }

  function createCircle(center, radiusKm, pointCount = 64) {
    const [lng, lat] = center;
    const coordinates = [];
    const earthRadius = 6371.0088;
    const angularDistance = radiusKm / earthRadius;
    const latRadians = (lat * Math.PI) / 180;
    const lngRadians = (lng * Math.PI) / 180;
    for (let index = 0; index <= pointCount; index += 1) {
      const bearing = (index / pointCount) * 2 * Math.PI;
      const pointLat = Math.asin(
        Math.sin(latRadians) * Math.cos(angularDistance) +
          Math.cos(latRadians) * Math.sin(angularDistance) * Math.cos(bearing),
      );
      const pointLng =
        lngRadians +
        Math.atan2(
          Math.sin(bearing) * Math.sin(angularDistance) * Math.cos(latRadians),
          Math.cos(angularDistance) - Math.sin(latRadians) * Math.sin(pointLat),
        );
      coordinates.push([(pointLng * 180) / Math.PI, (pointLat * 180) / Math.PI]);
    }
    return { type: "Feature", geometry: { type: "Polygon", coordinates: [coordinates] }, properties: {} };
  }

  function updateRadiusCircle() {
    if (!mapReady || state.lat == null || state.lng == null) return;
    const data = createCircle([state.lng, state.lat], state.radius);
    const source = map.getSource("search-radius");
    if (source) {
      source.setData(data);
      return;
    }
    map.addSource("search-radius", { type: "geojson", data });
    map.addLayer({
      id: "search-radius-fill",
      type: "fill",
      source: "search-radius",
      paint: { "fill-color": "#166534", "fill-opacity": 0.08 },
    });
    map.addLayer({
      id: "search-radius-line",
      type: "line",
      source: "search-radius",
      paint: { "line-color": "#166534", "line-width": 2, "line-opacity": 0.55 },
    });
  }

  function removeMapObjects() {
    placeMarkers.forEach(({ marker }) => marker.remove());
    placeMarkers = [];
    if (popup) {
      popup.remove();
      popup = null;
    }
    if (userMarker) {
      userMarker.remove();
      userMarker = null;
    }
    if (searchMarker) {
      searchMarker.remove();
      searchMarker = null;
    }
    if (mapReady) {
      ["search-radius-fill", "search-radius-line"].forEach((layer) => {
        if (map.getLayer(layer)) map.removeLayer(layer);
      });
      if (map.getSource("search-radius")) map.removeSource("search-radius");
    }
  }

  function updateUserMarker() {
    if (!mapReady || state.lat == null || state.lng == null) return;
    if (!userMarker) {
      userMarker = new maplibregl.Marker({ element: createUserMarkerElement(document) })
        .setLngLat([state.lng, state.lat])
        .addTo(map);
    } else {
      userMarker.setLngLat([state.lng, state.lat]);
    }
    updateRadiusCircle();
  }

  function updateSearchMarker() {
    if (!mapReady || state.lat == null || state.lng == null) return;
    if (!searchMarker) {
      searchMarker = new maplibregl.Marker({ element: createSearchMarkerElement(document) })
        .setLngLat([state.lng, state.lat])
        .addTo(map);
    } else {
      searchMarker.setLngLat([state.lng, state.lat]);
    }
    updateRadiusCircle();
  }

  function openPlace(place) {
    if (!mapReady) return;
    if (popup) popup.remove();
    const popupContent = createPlaceCard(document, place, {
      onSelect: openPlaceDetails,
      onHighlight: highlightPlace,
    });
    popup = new maplibregl.Popup({ closeButton: true, closeOnClick: true })
      .setLngLat([place.lng, place.lat])
      .setDOMContent(popupContent)
      .addTo(map);
    map.easeTo({ center: [place.lng, place.lat], zoom: Math.max(map.getZoom(), 13), duration: 350 });
  }

  function openPlaceDetails(place) {
    if (place.clinic_url) window.location.assign(place.clinic_url);
  }

  function highlightPlace(place, highlighted) {
    const match = placeMarkers.find(({ place: markerPlace }) => markerPlace.id === place.id);
    if (match) match.marker.getElement().classList.toggle("is-highlighted", highlighted);
  }

  function renderMapResults(results) {
    if (!mapReady) return;
    placeMarkers.forEach(({ marker }) => marker.remove());
    placeMarkers = [];
    results.forEach((place) => {
      const markerElement = createPlaceMarkerElement(document, place);
      const marker = new maplibregl.Marker({ element: markerElement })
        .setLngLat([place.lng, place.lat])
        .addTo(map);
      markerElement.addEventListener("click", (event) => {
        event.stopPropagation();
        openPlace(place);
      });
      markerElement.addEventListener("mouseenter", () => highlightPlace(place, true));
      markerElement.addEventListener("mouseleave", () => highlightPlace(place, false));
      placeMarkers.push({ marker, place });
    });
    if (results.length === 1) {
      map.easeTo({ center: [results[0].lng, results[0].lat], zoom: 14, duration: 350 });
    } else if (results.length > 1) {
      const bounds = new maplibregl.LngLatBounds();
      results.forEach((place) => bounds.extend([place.lng, place.lat]));
      map.fitBounds(bounds, { padding: 48, maxZoom: 14, duration: 450 });
    }
  }

  function renderResults(results, totalCount) {
    resultsContainer.replaceChildren();
    if (!results.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state compact-empty";
      const heading = document.createElement("h2");
      heading.textContent = state.lat == null ? "No search yet" : "No places found nearby";
      const message = document.createElement("p");
      message.className = "muted";
      message.textContent = state.lat == null
        ? "Your results will appear here after you choose a location."
        : state.radius === 20
          ? "No places found within 20 km. Try a different location or type."
          : "Try the next radius to widen your search.";
      empty.append(heading, message);
      resultsContainer.append(empty);
      appendRadiusSuggestion(resultsContainer, totalCount);
      return;
    }
    const summary = document.createElement("p");
    summary.className = "results-summary";
    summary.textContent = `${totalCount} place${totalCount === 1 ? "" : "s"} found`;
    resultsContainer.append(summary);
    const visibleResults = visibleResultsForPanel(results);
    visibleResults.forEach((place, index) => resultsContainer.append(createPlaceCard(document, place, {
      highlighted: index < highlightCount,
      onSelect: openPlaceDetails,
      onHighlight: highlightPlace,
    })));
    if (!state.showAll && results.length > highlightCount) {
      const showMore = document.createElement("button");
      showMore.type = "button";
      showMore.className = "button button-quiet show-more-button";
      showMore.textContent = `Show more (${results.length - highlightCount})`;
      showMore.addEventListener("click", () => {
        state = { ...state, showAll: true };
        renderResults(state.results, totalCount);
      });
      resultsContainer.append(showMore);
    }
    appendRadiusSuggestion(resultsContainer, totalCount);
  }

  function appendRadiusSuggestion(container, totalCount) {
    if (state.lat == null || totalCount >= highlightCount) return;
    const suggestedRadius = nextRadius(state.radius);
    if (suggestedRadius == null) return;
    const suggestion = document.createElement("div");
    suggestion.className = "radius-suggestion";
    const text = document.createElement("p");
    text.textContent = `Fewer than ${highlightCount} places found.`;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button button-small button-quiet";
    button.textContent = `Search within ${suggestedRadius} km`;
    button.addEventListener("click", () => {
      state = setRadius(state, suggestedRadius);
      renderControls();
      updateRadiusCircle();
      syncUrl();
      scheduleSearch();
    });
    suggestion.append(text, button);
    container.append(suggestion);
  }

  function visibleResultsForPanel(results) {
    return state.showAll ? results : results.slice(0, highlightCount);
  }

  async function searchNearby() {
    if (state.lat == null || state.lng == null) {
      renderResults([], 0);
      return;
    }
    const request = nearbyRequests.start();
    state = { ...state, loading: true, error: "" };
    syncUrl();
    setSearchStatus("Searching nearby…");
    try {
      const response = await fetch(`${nearbyUrl}?${nearbyQuery(state).toString()}`, { signal: request.signal });
      const payload = await response.json();
      if (!request.isCurrent()) return;
      if (!response.ok) throw new Error(payload?.error?.message || "Nearby search failed.");
      state = { ...state, loading: false, showAll: false, results: Array.isArray(payload.results) ? payload.results : [] };
      renderResults(state.results, Number(payload.total_count || 0));
      renderMapResults(state.results);
      setSearchStatus(state.results.length ? "Results updated." : "No places found nearby.");
    } catch (error) {
      if (error.name === "AbortError" || !request.isCurrent()) return;
      state = { ...state, loading: false, error: error.message };
      renderResults([], 0);
      setSearchStatus(error.message || "Nearby search failed.", true);
    } finally {
      request.finish();
    }
  }

  function scheduleSearch() {
    nearbyRequests.cancel();
    window.clearTimeout(debounceTimer);
    debounceTimer = window.setTimeout(() => searchNearby(), 250);
  }

  function selectOrigin(lat, lng, source = "user") {
    const next = setOrigin(state, lat, lng);
    if (next.lat == null) {
      setSearchStatus("That map point is not a valid coordinate.", true);
      return;
    }
    state = { ...next, originSource: source };
    syncUrl();
    if (source === "search") {
      if (userMarker) {
        userMarker.remove();
        userMarker = null;
      }
      updateSearchMarker();
      if (mapReady) map.easeTo({ center: [state.lng, state.lat], zoom: 11, duration: 350 });
    } else {
      if (searchMarker) {
        searchMarker.remove();
        searchMarker = null;
      }
      updateUserMarker();
    }
    setSearchStatus("Location selected. Searching nearby…");
    scheduleSearch();
  }

  function selectSearchMatch(match) {
    state = { ...state, searchMatches: [], searchError: "", searchLoading: false };
    renderAreaSearchResults();
    setAreaSearchStatus(`Searching near ${match.label}…`);
    selectOrigin(match.lat, match.lng, "search");
  }

  async function searchArea(event) {
    event.preventDefault();
    geocodeRequests.cancel();
    const request = geocodeRequests.start();
    state = {
      ...state,
      searchQuery: areaSearchInput.value,
      searchMatches: [],
      searchLoading: true,
      searchError: "",
    };
    renderAreaSearchResults();
    setAreaSearchStatus("Searching Pakistan areas…");
    try {
      const response = await fetch(`${geocodeUrl}?q=${encodeURIComponent(areaSearchInput.value)}`, { signal: request.signal });
      const payload = await response.json();
      if (!request.isCurrent()) return;
      if (!response.ok) throw new Error(payload?.error?.message || "Area search failed.");
      const matches = Array.isArray(payload.results) ? payload.results : [];
      state = { ...state, searchLoading: false, searchMatches: matches };
      renderAreaSearchResults();
      if (matches.length === 0) {
        setAreaSearchStatus("No matching Pakistan area found. Click the map to drop a pin.", true);
      } else if (matches.length === 1) {
        selectSearchMatch(matches[0]);
      } else {
        setAreaSearchStatus("Choose a matching area.");
      }
    } catch (error) {
      if (error.name === "AbortError" || !request.isCurrent()) return;
      state = { ...state, searchLoading: false, searchError: error.message };
      renderAreaSearchResults();
      setAreaSearchStatus(error.message || "Area search is unavailable. Click the map to drop a pin.", true);
    } finally {
      request.finish();
    }
  }

  function clearAll() {
    nearbyRequests.cancel();
    geocodeRequests.cancel();
    window.clearTimeout(debounceTimer);
    state = clearState();
    removeMapObjects();
    renderControls();
    renderResults([], 0);
    areaSearchInput.value = "";
    renderAreaSearchResults();
    setAreaSearchStatus("");
    window.history.replaceState({}, "", window.location.pathname);
    setSearchStatus("Choose a point on the map to search.");
    if (mapReady) map.easeTo({ center: defaultCenter, zoom: 5.2, pitch: 0, bearing: 0, duration: 350 });
  }

  function addBuildingsIfSupported() {
    if (buildingsAdded || !map.getStyle()?.layers) return;
    const sourceLayer = map.getStyle().layers.find((layer) => layer["source-layer"] === "building");
    if (!sourceLayer?.source) return;
    try {
      map.addLayer({
        id: "care-3d-buildings",
        type: "fill-extrusion",
        source: sourceLayer.source,
        "source-layer": "building",
        minzoom: 14,
        paint: {
          "fill-extrusion-color": "#b7c8bb",
          "fill-extrusion-height": ["coalesce", ["get", "render_height"], 6],
          "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0],
          "fill-extrusion-opacity": 0.75,
        },
      });
      buildingsAdded = true;
    } catch (error) {
      // A style without compatible building data is valid; 3D remains optional.
    }
  }

  function setMapMode(mode) {
    state = { ...state, mapMode: mode === "3d" ? "3d" : "2d" };
    renderControls();
    if (!mapReady) return;
    map.easeTo({ pitch: state.mapMode === "3d" ? 50 : 0, bearing: state.mapMode === "3d" ? -15 : 0, duration: 450 });
    if (state.mapMode === "3d") addBuildingsIfSupported();
  }

  function initializeMap() {
    if (!window.maplibregl) {
      setMapMessage("The map library could not load. You can still use the controls after the map is configured.");
      return;
    }
    if (!styleUrl) {
      setMapMessage("Map style is not configured. Set MAPTILER_STYLE_URL and reload the page.");
      return;
    }
    let style;
    try {
      style = new URL(styleUrl, window.location.href);
      if (apiKey && style.hostname.endsWith("maptiler.com") && !style.searchParams.has("key")) {
        style.searchParams.set("key", apiKey);
      }
      if (style.hostname.endsWith("maptiler.com") && !apiKey && !style.searchParams.has("key")) {
        setMapMessage("MapTiler API key is missing. Configure MAPTILER_API_KEY and reload the page.");
        return;
      }
    } catch (error) {
      setMapMessage("Map style URL is invalid. Configure MAPTILER_STYLE_URL and reload the page.");
      return;
    }
    try {
      map = new maplibregl.Map({
        container: mapContainer,
        style: style.toString(),
        center: state.lat == null ? defaultCenter : [state.lng, state.lat],
        zoom: state.lat == null ? 5.2 : 13,
        pitch: 0,
        attributionControl: true,
      });
      installStyleImageFallback(map);
      map.addControl(new maplibregl.NavigationControl(), "top-right");
      map.on("load", () => {
        mapReady = true;
        setMapMessage("");
        if (state.originSource === "search") updateSearchMarker();
        else updateUserMarker();
        renderMapResults(state.results);
        if (state.mapMode === "3d") addBuildingsIfSupported();
      });
      map.on("click", (event) => selectOrigin(event.lngLat.lat, event.lngLat.lng));
      map.on("error", () => setMapMessage("Map style failed to load. Check MAPTILER_STYLE_URL, MAPTILER_API_KEY, and provider access."));
    } catch (error) {
      setMapMessage("The map could not be initialized. Check the configured map provider.");
    }
  }

  async function loadPlaceTypes() {
    typesController?.abort();
    typesController = new AbortController();
    try {
      const response = await fetch(typesUrl, { signal: typesController.signal });
      const payload = await response.json();
      if (!response.ok) throw new Error("Place types could not be loaded.");
      const types = Array.isArray(payload.place_types) ? payload.place_types : [];
      if (state.type && !types.some((type) => type.key === state.type)) state = setType(state, "");
      typesContainer.replaceChildren();
      const allChip = createTypeChip(document, { key: "", label: "All types" }, state.type === "", (key) => {
        state = setType(state, key);
        renderControls();
        syncUrl();
        if (state.lat != null) scheduleSearch();
      });
      typesContainer.append(allChip);
      types.forEach((type) => {
        typesContainer.append(createTypeChip(document, type, state.type === type.key, (key) => {
          state = setType(state, key);
          renderControls();
          syncUrl();
          if (state.lat != null) scheduleSearch();
        }));
      });
      typesStatus.textContent = types.length ? "" : "No active place types are available yet.";
      renderControls();
    } catch (error) {
      if (error.name === "AbortError") return;
      typesStatus.textContent = "Place types could not be loaded.";
      typesStatus.classList.add("status-error");
    }
  }

  bindRadiusButtons(document, (radius) => {
    state = setRadius(state, radius);
    renderControls();
    syncUrl();
    updateRadiusCircle();
    if (state.lat != null) scheduleSearch();
  });
  areaSearchForm.addEventListener("submit", searchArea);
  document.querySelectorAll("[data-map-mode]").forEach((button) => {
    button.addEventListener("click", () => setMapMode(button.dataset.mapMode));
  });
  document.getElementById("clear-map").addEventListener("click", clearAll);
  document.getElementById("use-location").addEventListener("click", () => {
    if (!navigator.geolocation) {
      setSearchStatus("Location is unavailable in this browser. Click the map to drop a pin.", true);
      return;
    }
    setSearchStatus("Requesting your location…");
    navigator.geolocation.getCurrentPosition(
      (position) => selectOrigin(position.coords.latitude, position.coords.longitude),
      (error) => {
        const message = error.code === 1
          ? "Location permission was denied. Click the map to drop a pin."
          : error.code === 3
            ? "Location request timed out. Click the map to drop a pin."
            : "Your location is unavailable. Click the map to drop a pin.";
        setSearchStatus(message, true);
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 },
    );
  });

  renderControls();
  renderAreaSearchResults();
  renderResults([], 0);
  loadPlaceTypes();
  initializeMap();
  if (state.lat != null) scheduleSearch();
}
