function normalizedCoordinate(value) {
  return String(value ?? "").trim().replace(",", ".");
}

export function parseCoordinate(value, min, max) {
  const raw = normalizedCoordinate(value);
  if (!raw) return null;
  const number = Number(raw);
  if (!Number.isFinite(number) || number < min || number > max) return null;
  return number;
}

export function parseCoordinatePair(latitude, longitude) {
  const lat = parseCoordinate(latitude, -90, 90);
  const lng = parseCoordinate(longitude, -180, 180);
  if (lat === null || lng === null) return null;
  return { lat, lng };
}

export function formatCoordinate(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(6) : null;
}

export function coordinateInputSync(latitude, longitude) {
  const coordinates = parseCoordinatePair(latitude, longitude);
  if (!coordinates) return null;
  return {
    coordinates,
    latitude: formatCoordinate(coordinates.lat),
    longitude: formatCoordinate(coordinates.lng),
  };
}
