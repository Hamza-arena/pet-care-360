import { bindPhraseSearch } from "./phrase_search.js";
import { attachArrival, cameraTime, conservePower } from "./arrival_layer.js";
import {
  parseBounds,
  appendFilters,
  clearState,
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

import { groupPins, setupPanel } from "./discovery.js";

const page = document.querySelector(".find-care-page");
if (page) {
  const mapContainer = document.getElementById("care-map");
  const mapMessage = document.getElementById("map-message");
  const capability = document.getElementById("map-capability");
  const network = document.getElementById("network-status");
  const lightMode = conservePower(navigator);
  const threeD = page.querySelector('[data-map-mode="3d"]');
  const modes = page.querySelectorAll("[data-map-mode]");
  const searchStatus = document.getElementById("search-status");
  const resultsContainer = document.getElementById("results");
  const placement = document.getElementById("sponsored-placement");
  let placementTimer;
  let placementExpiry = 0;

  function renderSponsored(entry) {
    if (!placement) return;
    clearTimeout(placementTimer);
    placement.hidden = true;
    placement.replaceChildren();
    placementExpiry = 0;
    if (!entry?.place || !(entry.seconds_left > 0)) return;
    const label = document.createElement("strong");
    label.textContent = "Sponsored";
    const card = createPlaceCard(document, entry.place, { onSelect: openPlaceDetails });
    placement.append(label, card);
    placement.hidden = false;
    placementExpiry = Date.now() + entry.seconds_left * 1000;
    checkPlacement();
  }
  function checkPlacement() {
    if (!placementExpiry) return;
    const remaining = placementExpiry - Date.now();
    if (remaining <= 0) return renderSponsored(null);
    clearTimeout(placementTimer);
    placementTimer = setTimeout(checkPlacement, Math.min(2147483647, remaining));
  }
  window.addEventListener("pageshow", checkPlacement);
  document.addEventListener("visibilitychange", checkPlacement);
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

  const layout = page.querySelector(".find-care-layout");
  const defaults = { radius: Number(layout.dataset.radiusDefault), listView: layout.dataset.viewDefault === "list" };
  let state = stateFromUrl(window.location.href, defaults);
  const categorySelect = document.getElementById("category-filter");
  const speciesSelect = document.getElementById("species-filter");
  const nearbySort = document.getElementById("nearby-sort");
  const serviceInputs = [...page.querySelectorAll('input[name="service"]')];
  const typeCategories = JSON.parse(document.getElementById("type-categories").textContent);
  const careFilters = document.getElementById("care-filters");

  function validKey(select, key) {
    return select && [...select.options].some(o => o.value === key) ? key : "";
  }
  state.category = validKey(categorySelect, state.category);
  state.species = validKey(speciesSelect, state.species);
  state.services = state.services.filter(key => serviceInputs.some(i => i.value === key)).slice(0, 12);
  if (state.category && typeCategories[state.type] !== state.category) state.type = "";
  if (careFilters) careFilters.open = Boolean(state.species || state.services.length);
  let map = null;
  let mapReady = false;
  let buildingsAdded = false;
  let userMarker = null;
  let searchMarker = null;
  let placeMarkers = [];
  let popup = null;
  let selectedId = null;
  let gpsVersion = 0;
  const searchViewButton = document.getElementById("search-view");
  const viewHint = document.getElementById("view-hint");
  const panel = setupPanel(layout, list => {
    if (Boolean(state.listView) === list) return;
    state.listView = list;
    syncUrl();
    popup?.remove();
    if (!list && mapReady) {
      map.resize();
      restoreBounds();
      renderMapResults(state.results);
    }
    if (state.results.length) renderResults(state.results, state.total);
  });
  panel.setView(Boolean(state.listView), false);
  searchViewButton.addEventListener("click", searchView);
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

  function updateNetwork() {
    network.hidden = navigator.onLine;
    network.textContent = navigator.onLine ? "" : "Offline · Results may be outdated. Reconnect and search again.";
    if (!navigator.onLine) {
      nearbyRequests.cancel();
      window.clearTimeout(debounceTimer);
      popup?.remove();
      panel.setSheet("half");
      panel.scrollToTop();
      renderSponsored(null);
      setSearchStatus("Offline. Reconnect to refresh the map.", true);
    } else if (state.lat != null || state.bounds) {
      scheduleSearch();
    } else {
      setSearchStatus("Back online. Choose a location to search.");
    }
  }
  window.addEventListener("offline", updateNetwork);
  window.addEventListener("online", updateNetwork);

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
    const nextUrl = stateToUrl(state, window.location.href, defaults);
    window.history.replaceState({}, "", nextUrl);
  }

  function renderControls() {
    nearbySort.disabled = Boolean(state.bounds);
    nearbySort.value = state.sort || "distance";
    if (categorySelect) categorySelect.value = state.category || "";
    if (speciesSelect) speciesSelect.value = state.species || "";
    for (const input of serviceInputs) {
      input.checked = Boolean(state.services?.includes(input.value));
      input.disabled = !input.checked && state.services?.length >= 12;
    }
    if (careFilters) {
      const count = (state.species ? 1 : 0) + (state.services?.length || 0);
      document.getElementById("filter-count").textContent = count ? `(${count})` : "";
    }
    typesContainer.querySelectorAll("[data-type]").forEach(button => {
      const key = button.dataset.type;
      button.hidden = Boolean(key && state.category && typeCategories[key] !== state.category);
    });
    applyRadiusSelection(document, state.bounds ? null : state.radius);
    applyTypeSelection(document, state.type);
    document.querySelectorAll("[data-map-mode]").forEach((button) => {
      const selected = button.dataset.mapMode === state.mapMode;
      button.classList.toggle("is-selected", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    radiusLabel.textContent = state.bounds ? "Map area" : `${state.radius} km radius`;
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
    clearPins();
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

  function showPreview(place) {
    if (!mapReady) return;
    popup?.remove();
    selectedId = place.id;
    if (!state.showAll && state.results.indexOf(place) >= highlightCount) {
      state.showAll = true;
      renderResults(state.results, state.total);
    }
    const selectedCard = resultsContainer.querySelector(`[data-place-id="${Number(place.id)}"]`);
    selectedCard?.classList.add("is-current");
    if (panel.mobile.matches) panel.setSheet("collapsed");
    else if (selectedCard) panel.reveal(selectedCard);
    map.resize();
    const content = createPlaceCard(document, place, { onSelect: openPlaceDetails });
    const detach = attachArrival(map, place, content, layout.dataset.arrivalUrl);
    popup = new maplibregl.Popup({ offset: 23, maxWidth: "270px", closeOnClick: true })
      .setLngLat([place.lng, place.lat])
      .setDOMContent(content)
      .on("close", () => {
        detach();
        selectedCard?.classList.remove("is-current");
        selectedId = null;
        highlightPlace(place, false);
        popup = null;
      })
      .addTo(map);
    highlightPlace(place, true);
    map.easeTo({ center: [place.lng, place.lat], zoom: Math.max(map.getZoom(), 14), duration: cameraTime(300) });
  }

  function openPlaceDetails(place) {
    if (place.clinic_url) window.location.assign(place.clinic_url);
  }

  function highlightPlace(place, highlighted) {
    const match = placeMarkers.find(group => group.places.some(item => item.id === place.id));
    match?.marker.getElement().classList.toggle("is-highlighted",
      highlighted || match.places.some(item => item.id === selectedId));
  }

  function openCluster(places) {
    popup?.remove();
    const first = places[0];
    const separate = places.some(p => p.lat !== first.lat || p.lng !== first.lng);
    if (separate && map.getZoom() < map.getMaxZoom() - 0.1) {
      const bounds = new maplibregl.LngLatBounds();
      places.forEach(p => bounds.extend([p.lng, p.lat]));
      map.fitBounds(bounds, { padding: 34, duration: cameraTime(350) });
      return;
    }
    const menu = document.createElement("div");
    menu.className = "cluster-options";
    for (const place of places) {
      const choice = document.createElement("button");
      choice.type = "button";
      choice.textContent = place.name;
      choice.addEventListener("click", () => showPreview(place));
      menu.append(choice);
    }
    popup = new maplibregl.Popup({ offset: 22 })
      .setLngLat([first.lng, first.lat]).setDOMContent(menu).addTo(map);
  }

  function drawPins() {
    if (!mapReady || state.listView) return;
    const groups = groupPins(state.results, coords => map.project(coords));
    const previous = new Map(placeMarkers.map(item => [item.key, item]));
    placeMarkers = groups.map(({ places }) => {
      const key = places.map(p => p.id).join(",");
      const existing = previous.get(key);
      if (existing) {
        previous.delete(key);
        return existing;
      }
      const place = places[0];
      const clustered = places.length > 1;
      const element = clustered ? document.createElement("button") : createPlaceMarkerElement(document, place);
      if (clustered) {
        element.type = "button";
        element.className = "place-cluster";
        element.textContent = String(places.length);
        element.setAttribute("aria-label", `Explore ${places.length} places`);
      }
      element.classList.toggle("is-highlighted", places.some(p => p.id === selectedId));
      element.addEventListener("click", event => {
        event.stopPropagation();
        if (clustered) openCluster(places);
        else showPreview(place);
      });
      // MapLibre assigns a generic label during addTo. Restore the specific action.
      const label = element.getAttribute("aria-label");
      const marker = new maplibregl.Marker({ element }).setLngLat([place.lng, place.lat]).addTo(map);
      element.setAttribute("aria-label", label);
      return { key, marker, places };
    });
    previous.forEach(({ marker }) => marker.remove());
  }

  function clearPins() {
    popup?.remove();
    placeMarkers.forEach(({ marker }) => marker.remove());
    placeMarkers = [];
  }

  function renderMapResults(results) {
    if (!mapReady || state.listView) return;
    drawPins();
    if (state.bounds) return;
    if (results.length === 1) {
      map.easeTo({ center: [results[0].lng, results[0].lat], zoom: 14, duration: cameraTime(350) });
    } else if (results.length > 1) {
      const bounds = new maplibregl.LngLatBounds();
      results.forEach(place => bounds.extend([place.lng, place.lat]));
      map.fitBounds(bounds, { padding: 36, maxZoom: 14, duration: cameraTime(450) });
    } else if (state.lat != null) {
      map.easeTo({ center: [state.lng, state.lat], zoom: 11, duration: cameraTime(300) });
    }
  }

  function restoreBounds() {
    if (!state.bounds || !mapReady || state.listView) return;
    const { west, south, east, north } = state.bounds;
    map.fitBounds([[west, south], [east, north]], { duration: 0 });
  }

  function searchView() {
    if (!mapReady) return;
    const bounds = parseBounds(map.getBounds().toArray().flat());
    viewHint.hidden = Boolean(bounds);
    if (!bounds) {
      viewHint.textContent = "Zoom in to search a smaller area.";
      return;
    }
    cancelLocation();
    removeMapObjects();
    areaSearchInput.value = "";
    state = { ...state, lat: null, lng: null, originSource: null, bounds };
    renderControls();
    syncUrl();
    scheduleSearch();
  }

  function chooseRadius(radius) {
    state = setRadius(state, radius);
    if (state.bounds) {
      const { west, south, east, north } = state.bounds;
      selectOrigin((north + south) / 2, (west + east) / 2);
      return;
    }
    renderControls();
    syncUrl();
    updateRadiusCircle();
    if (state.lat != null) scheduleSearch();
  }

  function appendPager(total) {
    const start = state.offset || 0;
    for (const [label, offset] of [["Previous page", start - 100], ["Next page", start + 100]]) {
      if (offset < 0 || offset >= total) continue;
      const button = document.createElement("button");
      button.className = "button button-quiet";
      button.type = "button";
      button.textContent = label;
      button.addEventListener("click", () => scheduleSearch(offset, true));
      resultsContainer.append(button);
    }
  }

  function renderResults(results, totalCount) {
    resultsContainer.replaceChildren();
    if (!results.length) renderSponsored(null);
    panel.jump.textContent = totalCount ? `${totalCount} place${totalCount === 1 ? "" : "s"}` : "Search filters";
    if (!results.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state compact-empty";
      const heading = document.createElement("h2");
      heading.textContent = state.bounds ? "No places in this area" : state.lat == null ? "No search yet" : "No places found nearby";
      const message = document.createElement("p");
      message.className = "muted";
      message.textContent = state.bounds ? "Move the map or try another service." : state.lat == null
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
    const start = state.offset || 0;
    summary.textContent = totalCount > results.length
      ? `${start + 1}–${start + results.length} of ${totalCount} places${state.listView ? "" : " · Pins for this page"}`
      : `${totalCount} place${totalCount === 1 ? "" : "s"} found`;
    resultsContainer.append(summary);
    const visibleResults = visibleResultsForPanel(results);
    visibleResults.forEach((place, index) => resultsContainer.append(createPlaceCard(document, place, {
      highlighted: index < highlightCount,
      onSelect: openPlaceDetails,
      onHighlight: highlightPlace,
      onMap: mapReady ? selected => {
        if (state.listView) panel.setView(false);
        showPreview(selected);
      } : null,
    })));
    if (!state.listView && !state.showAll && results.length > highlightCount) {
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
    appendPager(totalCount);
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
    button.addEventListener("click", () => chooseRadius(suggestedRadius));
    suggestion.append(text, button);
    container.append(suggestion);
  }

  function visibleResultsForPanel(results) {
    return state.listView || state.showAll ? results : results.slice(0, highlightCount);
  }

  async function searchNearby(reveal = false) {
    const request = nearbyRequests.start();
    const params = state.bounds ? new URLSearchParams(state.bounds) : nearbyQuery(state);
    if (state.bounds) appendFilters(params, state);
    if (state.offset) params.set("offset", String(state.offset));
    if (placement) params.set("include_sponsored", "1");
    const url = state.bounds ? layout.dataset.viewportUrl : nearbyUrl;
    try {
      const response = await fetch(`${url}?${params}`, { signal: request.signal });
      const payload = await response.json();
      if (!request.isCurrent()) return;
      if (!response.ok) throw new Error(payload?.error?.message || "Search unavailable.");
      const total = Number(payload.total_count);
      if (!payload.results.length && state.offset > 0) {
        scheduleSearch();
        return;
      }
      state = { ...state, loading: false, showAll: false, results: payload.results, total };
      renderSponsored(payload.sponsored);
      renderResults(state.results, total);
      renderMapResults(state.results);
      setSearchStatus(state.bounds ? "Map area · Sorted by name" : state.sort === "hours"
        ? "Scheduled open, unknown, closed · Call to confirm" : "Nearby · Straight-line distance");
      if (reveal) panel.reveal(resultsContainer.firstElementChild);
    } catch (error) {
      if (error.name === "AbortError" || !request.isCurrent()) return;
      state = { ...state, loading: false, error: error.message };
      panel.jump.textContent = "Search filters";
      setSearchStatus("Search failed. Check your connection and try again.", true);
      const retry = document.createElement("button");
      retry.className = "button";
      retry.type = "button";
      retry.textContent = "Retry search";
      retry.addEventListener("click", () => scheduleSearch(state.offset, true));
      resultsContainer.replaceChildren(retry);
      panel.reveal(retry);
    } finally {
      request.finish();
    }
  }

  function scheduleSearch(offset = 0, reveal = false) {
    if (!navigator.onLine) {
      setSearchStatus("Offline. Reconnect to refresh the map.", true);
      return;
    }
    nearbyRequests.cancel();
    renderSponsored(null);
    window.clearTimeout(debounceTimer);
    clearPins();
    state = { ...state, offset, loading: true, error: "", results: [], total: 0 };
    resultsContainer.replaceChildren();
    panel.jump.textContent = "Searching…";
    setSearchStatus("Searching…");
    syncUrl();
    debounceTimer = window.setTimeout(() => searchNearby(reveal), 250);
  }

  function cancelLocation() {
    gpsVersion++;
    geocodeRequests.cancel();
    state = { ...state, searchMatches: [], searchLoading: false };
    renderAreaSearchResults();
    setAreaSearchStatus("");
  }

  function selectOrigin(lat, lng, source = "user") {
    cancelLocation();
    if (source !== "search") areaSearchInput.value = "";
    const next = setOrigin(state, lat, lng);
    if (next.lat == null) {
      setSearchStatus("That map point is not a valid coordinate.", true);
      return;
    }
    state = { ...next, originSource: source };
    renderControls();
    syncUrl();
    if (source === "search") {
      if (userMarker) {
        userMarker.remove();
        userMarker = null;
      }
      updateSearchMarker();
      if (mapReady) map.easeTo({ center: [state.lng, state.lat], zoom: 11, duration: cameraTime(350) });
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
    selectOrigin(match.lat, match.lng, "search");
    setAreaSearchStatus(`Near ${match.label}`);
  }

  async function searchArea(event) {
    event.preventDefault();
    cancelLocation();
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
    resetPhrase();
    nearbyRequests.cancel();
    cancelLocation();
    viewHint.hidden = true;
    panel.setView(defaults.listView, false);
    panel.scrollToTop();
    window.clearTimeout(debounceTimer);
    state = { ...clearState(), ...defaults };
    removeMapObjects();
    renderControls();
    renderResults([], 0);
    areaSearchInput.value = "";
    renderAreaSearchResults();
    setAreaSearchStatus("");
    window.history.replaceState({}, "", window.location.pathname);
    setSearchStatus("Choose a point on the map to search.");
    if (mapReady) {
      map.resize();
      if (buildingsAdded) map.setLayoutProperty("care-3d-buildings", "visibility", "none");
      capability.hidden = !lightMode;
      map.easeTo({ center: defaultCenter, zoom: 5.2, pitch: 0, bearing: 0, duration: cameraTime(350) });
    }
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
          "fill-extrusion-height": ["to-number", ["get", "render_height"], 0],
          "fill-extrusion-base": ["to-number", ["get", "render_min_height"], 0],
          "fill-extrusion-opacity": 0.75,
        },
      });
      buildingsAdded = Boolean(map.getLayer("care-3d-buildings"));
    } catch (error) {
      // A style without compatible building data is valid; 3D remains optional.
    }
  }

  function setMapMode(mode) {
    if (!mapReady || (mode === "3d" && lightMode)) return;
    state = { ...state, mapMode: mode === "3d" ? "3d" : "2d" };
    renderControls();
    map.easeTo({ pitch: state.mapMode === "3d" ? 50 : 0, bearing: state.mapMode === "3d" ? -15 : 0, duration: cameraTime(450) });
    if (state.mapMode === "3d") addBuildingsIfSupported();
    if (buildingsAdded) map.setLayoutProperty("care-3d-buildings", "visibility", state.mapMode === "3d" ? "visible" : "none");
    if (!lightMode) {
      capability.hidden = state.mapMode !== "3d" || buildingsAdded;
      capability.textContent = "Tilt only · No 3D building layer. Choose 2D for a flat map.";
    }
  }

  function unavailable(message) {
    mapReady = false;
    clearPins();
    state.mapMode = "2d";
    searchViewButton.hidden = true;
    capability.hidden = true;
    modes.forEach(button => { button.disabled = true; });
    renderControls();
    if (state.results.length) renderResults(state.results, state.total);
    setMapMessage(message + " Use List for search and directions.");
  }

  function initializeMap() {
    modes.forEach(button => { button.disabled = true; });
    if (!window.maplibregl) {
      unavailable("The map library could not load.");
      return;
    }
    if (!styleUrl) {
      unavailable("Map style is not configured.");
      return;
    }
    let style;
    try {
      style = new URL(styleUrl, window.location.href);
      if (apiKey && style.hostname.endsWith("maptiler.com") && !style.searchParams.has("key")) {
        style.searchParams.set("key", apiKey);
      }
      if (style.hostname.endsWith("maptiler.com") && !apiKey && !style.searchParams.has("key")) {
        unavailable("MapTiler API key is missing.");
        return;
      }
    } catch (error) {
      unavailable("Map style URL is invalid.");
      return;
    }
    try {
      map = new maplibregl.Map({
        container: mapContainer,
        style: style.toString(),
        center: state.lat == null ? defaultCenter : [state.lng, state.lat],
        zoom: state.lat == null ? 5.2 : 13,
        pitch: 0,
        maxPitch: lightMode ? 0 : 60,
        fadeDuration: cameraTime(300),
        attributionControl: true,
      });
      installStyleImageFallback(map);
      map.addControl(new maplibregl.NavigationControl(), "top-right");
      new ResizeObserver(() => {
        if (mapReady && !state.listView) map.resize();
      }).observe(mapContainer);
      map.on("moveend", () => {
        viewHint.hidden = true;
        drawPins();
      });
      map.on("load", () => {
        mapReady = true;
        modes.forEach(button => { button.disabled = false; });
        threeD.disabled = lightMode;
        if (lightMode) {
          capability.textContent = "2D only · Conserving device resources.";
          capability.hidden = false;
        }
        searchViewButton.hidden = false;
        map.resize();
        restoreBounds();
        if (state.results.length) renderResults(state.results, state.total);
        setMapMessage("");
        if (state.originSource === "search") updateSearchMarker();
        else updateUserMarker();
        renderMapResults(state.results);
        if (state.mapMode === "3d") addBuildingsIfSupported();
      });
      map.on("click", (event) => selectOrigin(event.lngLat.lat, event.lngLat.lng));
      map.on("webglcontextlost", () => unavailable("Graphics interrupted. Reload to retry the map."));
      map.on("error", () => {
        setMapMessage("Map imagery unavailable. Try List or reload when online.");
      });
    } catch (error) {
      unavailable("WebGL map unavailable.");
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
      if (state.type && !types.some((type) => type.key === state.type)) {
        state = setType(state, "");
        syncUrl();
        if (state.lat != null || state.bounds) scheduleSearch();
      }
      typesContainer.replaceChildren();
      const allChip = createTypeChip(document, { key: "", label: "All types" }, state.type === "", (key) => {
        state = setType(state, key);
        renderControls();
        syncUrl();
        if (state.lat != null || state.bounds) scheduleSearch();
      });
      typesContainer.append(allChip);
      types.forEach((type) => {
        typesContainer.append(createTypeChip(document, type, state.type === type.key, (key) => {
          state = setType(state, key);
          renderControls();
          syncUrl();
          if (state.lat != null || state.bounds) scheduleSearch();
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

  bindRadiusButtons(document, chooseRadius);
  nearbySort.addEventListener("change", () => {
    state.sort = nearbySort.value;
    syncUrl();
    if (state.lat != null && !state.bounds) scheduleSearch();
  });
  const resetPhrase = bindPhraseSearch(({ animal, services, area }) => {
    if (area) {
      nearbyRequests.cancel();
      window.clearTimeout(debounceTimer);
      removeMapObjects();
      renderSponsored(null);
      state = { ...state, bounds: null, lat: null, lng: null, originSource: null, results: [], total: 0, loading: false };
      renderResults([], 0);
      setSearchStatus("Choose an area or point to search.");
    }
    state = { ...state, type: "", category: "", species: animal, services, offset: 0 };
    if (careFilters) careFilters.open = true;
    renderControls();
    syncUrl();
    if (area) {
      areaSearchInput.value = area;
      areaSearchForm.requestSubmit();
    } else if (state.lat != null || state.bounds) scheduleSearch();
    else areaSearchInput.focus();
  });
  for (const control of [categorySelect, speciesSelect, ...serviceInputs]) {
    control?.addEventListener("change", () => {
      state.category = categorySelect?.value || "";
      state.species = speciesSelect?.value || "";
      state.services = serviceInputs.filter(input => input.checked).map(input => input.value);
      if (state.category && typeCategories[state.type] !== state.category) state.type = "";
      renderControls();
      syncUrl();
      if (state.lat != null || state.bounds) scheduleSearch();
    });
  }
  areaSearchInput.addEventListener("input", cancelLocation);
  areaSearchForm.addEventListener("submit", searchArea);
  page.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !popup) return;
    const target = placeMarkers.find(group => group.places.some(item => item.id === selectedId));
    popup.remove();
    popup = null;
    target?.marker.getElement().focus({ preventScroll: true });
  });
  document.querySelectorAll("[data-map-mode]").forEach((button) => {
    button.addEventListener("click", () => setMapMode(button.dataset.mapMode));
  });
  document.getElementById("clear-map").addEventListener("click", clearAll);
  document.getElementById("use-location").addEventListener("click", () => {
    cancelLocation();
    const token = gpsVersion;
    if (!navigator.geolocation) {
      setSearchStatus("Location is unavailable in this browser. Click the map to drop a pin.", true);
      return;
    }
    setSearchStatus("Requesting your location…");
    navigator.geolocation.getCurrentPosition(
      (position) => token === gpsVersion && selectOrigin(position.coords.latitude, position.coords.longitude),
      (error) => {
        if (token !== gpsVersion) return;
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
  if (!navigator.onLine) updateNetwork();
  if (state.lat != null || state.bounds) scheduleSearch(state.offset);
}
