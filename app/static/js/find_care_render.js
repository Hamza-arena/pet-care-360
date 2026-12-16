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
  appendText(document, card, "p", `${place.type_label || place.type || "Place"} · ${Number(place.distance_km || 0).toFixed(1)} km`, "place-card-meta");
  if (place.address) appendText(document, card, "p", place.address, "place-card-address");
  if (place.phone) appendText(document, card, "p", place.phone, "place-card-phone");
  card.addEventListener("click", () => options.onSelect?.(place));
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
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
  marker.setAttribute("aria-label", `Open ${String(place.name || "place")}`);
  marker.title = String(place.name || "Place");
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
