function safeTypeClass(type) {
  return String(type || "place").replace(/[^a-z0-9_-]/gi, "-").toLowerCase();
}

function appendText(document, parent, tagName, text, className) {
  const element = document.createElement(tagName);
  if (className) element.className = className;
  element.textContent = text == null ? "" : String(text);
  parent.append(element);
  return element;
}

export function createPlaceCard(document, place, options = {}) {
  if (typeof options === "function") options = { onSelect: options };
  const card = document.createElement("article");
  card.className = `place-card${options.highlighted ? " highlighted" : ""}`;
  card.tabIndex = 0;
  card.dataset.placeId = String(place.id);
  appendText(document, card, "h3", place.name || "Unnamed place", "place-card-name");
  const distance = place.distance_km == null ? "" : ` · ${Number(place.distance_km).toFixed(1)} km`;
  appendText(document, card, "p", (place.type_label || place.type || "Place") + distance, "place-card-meta");
  if (place.address) appendText(document, card, "p", place.address, "place-card-address");
  if (place.phone) {
    const call = appendText(document, card, "a", place.phone, "place-card-phone");
    call.href = "tel:" + place.phone.replace(/[^+0-9]/g, "");
  }
  const actions = appendText(document, card, "div", "", "card-actions");
  if (options.onMap) {
    const locate = appendText(document, actions, "button", "Show on map");
    locate.type = "button";
    locate.addEventListener("click", () => options.onMap(place));
  } else if (place.lat != null && place.lng != null) {
    const route = appendText(document, actions, "a", "Directions");
    route.href = `https://www.google.com/maps/dir/?api=1&destination=${Number(place.lat)},${Number(place.lng)}`;
    route.target = "_blank";
    route.rel = "noopener";
  }
  if (place.clinic_url?.startsWith("/") && !place.clinic_url.startsWith("//")) {
    appendText(document, actions, "a", "Details →").href = place.clinic_url;
  }
  card.addEventListener("click", event => {
    if (!event.target.closest("button,a")) options.onSelect?.(place);
  });
  card.addEventListener("keydown", (event) => {
    if (event.target === card && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      options.onSelect?.(place);
    }
  });
  card.addEventListener("mouseenter", () => options.onHighlight?.(place, true));
  card.addEventListener("mouseleave", () => options.onHighlight?.(place, false));
  card.addEventListener("focus", () => options.onHighlight?.(place, true));
  card.addEventListener("blur", () => options.onHighlight?.(place, false));
  return card;
}

export function applyRadiusSelection(document, radius) {
  document.querySelectorAll("[data-radius]").forEach((button) => {
    const selected = Number(button.dataset.radius) === Number(radius);
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
}

export function bindRadiusButtons(document, onSelect) {
  document.querySelectorAll("[data-radius]").forEach((button) => {
    button.addEventListener("click", () => onSelect(Number(button.dataset.radius)));
  });
}

export function applyTypeSelection(document, type) {
  document.querySelectorAll("[data-type]").forEach((button) => {
    const selected = button.dataset.type === type;
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
}

export function createPlaceMarkerElement(document, place) {
  const marker = document.createElement("button");
  marker.type = "button";
  marker.className = `place-marker marker-${safeTypeClass(place.type)}`;
  const category = safeTypeClass(place.type);
  const icon = /groom/.test(category) ? "✂" : /store|shop/.test(category) ? "🛍" :
    /clinic|hospital|vet|emergency|pharmacy/.test(category) ? "✚" : "🐾";
  marker.textContent = icon;
  marker.setAttribute("aria-label", `Open ${String(place.name || "place")}`);
  marker.title = `${place.name || "Place"} · ${place.type_label || category}`;
  return marker;
}

export function createUserMarkerElement(document) {
  const marker = document.createElement("span");
  marker.className = "user-marker";
  marker.setAttribute("aria-label", "Your selected location");
  return marker;
}

export function createSearchMarkerElement(document) {
  const marker = document.createElement("span");
  marker.className = "search-marker";
  marker.setAttribute("aria-label", "Search result location");
  return marker;
}

export function createTypeChip(document, type, selected, onSelect) {
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = `type-chip${selected ? " is-selected" : ""}`;
  chip.dataset.type = type.key;
  chip.setAttribute("aria-pressed", String(selected));
  chip.textContent = type.label;
  chip.addEventListener("click", () => onSelect(type.key));
  return chip;
}
