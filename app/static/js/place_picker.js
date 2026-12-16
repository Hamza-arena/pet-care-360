import { coordinateInputSync, formatCoordinate, parseCoordinatePair } from "./place_picker_state.js";
import { installStyleImageFallback } from "./maplibre_helpers.js";

(function () {
  const container = document.getElementById("place-map");
  if (!container || !window.maplibregl) return;

  const latInput = document.getElementById("latitude");
  const lngInput = document.getElementById("longitude");
  const status = document.getElementById("map-status");
  const defaultCenter = [
    Number(container.dataset.defaultLng),
    Number(container.dataset.defaultLat),
  ];
  const existing = parseCoordinatePair(container.dataset.lat, container.dataset.lng);
  const hasExisting = existing !== null;
  const center = hasExisting ? [existing.lng, existing.lat] : defaultCenter;
  const styleUrl = container.dataset.styleUrl;
  const apiKey = container.dataset.apiKey;
  const style = new URL(styleUrl);
  if (apiKey && style.hostname.endsWith("maptiler.com") && !style.searchParams.has("key")) {
    style.searchParams.set("key", apiKey);
  }

  let marker;
  let buildingsAdded = false;
  const map = new maplibregl.Map({
    container,
    style: style.toString(),
    center,
    zoom: hasExisting ? 14 : 5.2,
    pitch: 0,
    attributionControl: true,
  });
  installStyleImageFallback(map);

  function setStatus(message, isError) {
    status.textContent = message;
    status.classList.toggle("status-error", Boolean(isError));
  }

  function writeCoordinates(lngLat) {
    const lat = formatCoordinate(lngLat.lat);
    const lng = formatCoordinate(lngLat.lng);
    if (lat === null || lng === null) return;
    latInput.value = lat;
    lngInput.value = lng;
    setStatus(`Selected location: ${lat}, ${lng}`, false);
  }

  function placeMarker(lngLat, moveMap) {
    if (!marker) {
      marker = new maplibregl.Marker({ draggable: true, color: "#166534" })
        .setLngLat(lngLat)
        .addTo(map);
      marker.on("dragend", () => writeCoordinates(marker.getLngLat()));
    } else {
      marker.setLngLat(lngLat);
    }
    writeCoordinates(lngLat);
    if (moveMap) map.easeTo({ center: lngLat, zoom: Math.max(map.getZoom(), 14) });
  }

  function syncFromCoordinateInputs() {
    const synced = coordinateInputSync(latInput.value, lngInput.value);
    if (!synced) return;
    placeMarker(synced.coordinates, true);
  }

  map.on("load", () => {
    if (hasExisting) placeMarker(existing, false);
    if (!apiKey && style.hostname.endsWith("maptiler.com")) {
      setStatus("Add MAPTILER_API_KEY to load the MapTiler style. Coordinates can still be entered manually.", true);
    }
  });
  map.on("click", (event) => placeMarker(event.lngLat, true));
  map.on("error", () => setStatus("Map style could not be loaded. Enter valid coordinates manually or configure the provider.", true));
  latInput.addEventListener("input", syncFromCoordinateInputs);
  lngInput.addEventListener("input", syncFromCoordinateInputs);

  function tryAddBuildings() {
    if (buildingsAdded || !map.getStyle() || !map.getStyle().layers) return;
    const layers = map.getStyle().layers;
    const sourceLayer = layers.find((layer) => layer['source-layer'] === 'building');
    if (!sourceLayer || !sourceLayer.source) return;
    try {
      map.addLayer({
        id: "phase1-3d-buildings",
        type: "fill-extrusion",
        source: sourceLayer.source,
        "source-layer": "building",
        minzoom: 14,
        paint: { "fill-extrusion-color": "#b7c8bb", "fill-extrusion-height": ["coalesce", ["get", "render_height"], 6], "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0], "fill-extrusion-opacity": 0.75 },
      });
      buildingsAdded = true;
    } catch (error) {
      // A provider style without building data is valid; 3D remains optional.
    }
  }

  document.querySelectorAll("[data-map-mode]").forEach((button) => {
    button.addEventListener("click", () => {
      const is3d = button.dataset.mapMode === "3d";
      document.querySelectorAll("[data-map-mode]").forEach((item) => item.classList.toggle("is-selected", item === button));
      map.easeTo({ pitch: is3d ? 50 : 0, bearing: is3d ? -15 : 0, duration: 500 });
      if (is3d) tryAddBuildings();
    });
  });
})();
