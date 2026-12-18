const source = "arrival-outline";

export function cameraTime(milliseconds) {
  return matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : milliseconds;
}

export function conservePower(device) {
  return Boolean(device.connection?.saveData || (device.deviceMemory && device.deviceMemory <= 2) ||
    (device.hardwareConcurrency && device.hardwareConcurrency <= 2));
}

export function matchesSelection(place, data) {
  return place.id === data.id && place.name === data.name && place.lat === data.lat && place.lng === data.lng;
}

function removeOutline(map) {
  for (const layer of ["arrival-border", "arrival-fill"]) {
    if (map.getLayer(layer)) map.removeLayer(layer);
  }
  if (map.getSource(source)) map.removeSource(source);
}

function highlight(map, ring) {
  const geometry = { type: "Polygon", coordinates: [ring] };
  map.addSource(source, { type: "geojson", data: { type: "Feature", properties: {}, geometry } });
  map.addLayer({ id: "arrival-fill", source, type: "fill",
    paint: { "fill-color": "#fbb630", "fill-opacity": 0.46 } });
  map.addLayer({ id: "arrival-border", source, type: "line",
    paint: { "line-color": "#87390e", "line-width": 3 } });
  const bounds = new maplibregl.LngLatBounds();
  for (const point of ring) bounds.extend(point);
  map.fitBounds(bounds, { padding: 54, maxZoom: 18, bearing: map.getBearing(), duration: cameraTime(350) });
}

// Request a single checked branch on selection. Never snap to the nearest rendered polygon.
export function attachArrival(map, place, container, endpoint) {
  const request = new AbortController();
  const note = document.createElement("p");
  note.className = "arrival-summary";
  note.setAttribute("role", "status");
  note.textContent = "Checking arrival details…";
  container.append(note);
  let visible = false;
  async function load() {
    try {
      const response = await fetch(endpoint.replace("/0/arrival", "/" + Number(place.id) + "/arrival"),
        { cache: "no-store", signal: request.signal });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (request.signal.aborted) return;
      if (!matchesSelection(place, data)) throw new Error();
      const guide = data.guide;
      const lines = [];
      if (guide?.entrance) lines.push("Entrance · " + guide.entrance);
      if (guide?.parking) lines.push("Parking · " + guide.parking);
      if (!guide?.footprint) lines.push("Pin only · No verified building outline.");
      note.textContent = lines.join("\n");
      if (!guide?.footprint) return;
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "button button-small arrival-toggle";
      toggle.textContent = "Highlight building";
      toggle.setAttribute("aria-pressed", "false");
      toggle.addEventListener("click", event => {
        event.stopPropagation();
        try {
          if (visible) removeOutline(map);
          else highlight(map, guide.footprint);
          visible = !visible;
          toggle.setAttribute("aria-pressed", String(visible));
          toggle.textContent = visible ? "Hide building outline" : "Highlight building";
        } catch {
          removeOutline(map);
          toggle.remove();
          note.textContent += "\nOutline unavailable. Use the pin.";
        }
      });
      container.append(toggle);
    } catch {
      if (!request.signal.aborted) note.textContent = "Arrival details unavailable. Confirm with the branch.";
    }
  }
  load();
  return () => {
    request.abort();
    if (visible) removeOutline(map);
  };
}
