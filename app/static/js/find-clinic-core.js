/* Pure geo logic for Find a Clinic: point-in-polygon (draw area),
   haversine radius filtering and nearest-clinic fallback.
   Shared by the page script and node-based tests. No DOM, no network. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  root.PC360FindClinic = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  function haversineKm(lat1, lng1, lat2, lng2) {
    var rad = Math.PI / 180;
    var dLat = (lat2 - lat1) * rad;
    var dLng = (lng2 - lng1) * rad;
    var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) *
      Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  /* Ray-casting point-in-polygon. Polygon: [[lng, lat], ...], open or
     closed ring. Points on an edge count as inside. */
  function pointInPolygon(lng, lat, polygon) {
    if (!polygon || polygon.length < 3) return false;
    var inside = false;
    var n = polygon.length;
    for (var i = 0, j = n - 1; i < n; j = i++) {
      var xi = polygon[i][0], yi = polygon[i][1];
      var xj = polygon[j][0], yj = polygon[j][1];
      if (onSegment(lng, lat, xj, yj, xi, yi)) return true;
      var intersects = ((yi > lat) !== (yj > lat)) &&
        (lng < (xj - xi) * (lat - yi) / (yj - yi) + xi);
      if (intersects) inside = !inside;
    }
    return inside;
  }

  function onSegment(px, py, x1, y1, x2, y2) {
    var cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1);
    if (Math.abs(cross) > 1e-12) return false;
    var dot = (px - x1) * (px - x2) + (py - y1) * (py - y2);
    return dot <= 1e-12;
  }

  function polygonCentroid(polygon) {
    if (!polygon || !polygon.length) return null;
    var lat = 0, lng = 0;
    polygon.forEach(function (p) { lng += p[0]; lat += p[1]; });
    return { lat: lat / polygon.length, lng: lng / polygon.length };
  }

  /* Clinics: [{lat, lng, ...}]. Returns copies with distance_km added,
     sorted nearest first. Clinics without coordinates are dropped. */
  function withDistances(clinics, center) {
    if (!center) return [];
    return clinics
      .filter(function (c) { return isFinite(c.lat) && isFinite(c.lng); })
      .map(function (c) {
        var copy = {};
        for (var k in c) copy[k] = c[k];
        copy.distance_km = haversineKm(center.lat, center.lng, c.lat, c.lng);
        return copy;
      })
      .sort(function (a, b) { return a.distance_km - b.distance_km; });
  }

  function withinRadius(clinics, center, radiusKm) {
    return withDistances(clinics, center).filter(function (c) {
      return c.distance_km <= radiusKm;
    });
  }

  function insidePolygon(clinics, polygon) {
    return clinics.filter(function (c) {
      return isFinite(c.lat) && isFinite(c.lng) &&
        pointInPolygon(c.lng, c.lat, polygon);
    });
  }

  /* Nearest clinic to a center, optionally only those beyond a radius
     (the no-result fallback: "sab se qareebi clinic X km door hai"). */
  function nearestClinic(clinics, center, beyondKm) {
    var sorted = withDistances(clinics, center);
    for (var i = 0; i < sorted.length; i++) {
      if (beyondKm == null || sorted[i].distance_km > beyondKm) {
        return sorted[i];
      }
    }
    return null;
  }

  /* Thin a freehand trace: drop points closer than minDeg to the last
     kept point, then cap the vertex count for edit handles. */
  function simplifyPolygon(points, maxVertices) {
    if (!points || points.length < 3) return points || [];
    var kept = [points[0]];
    for (var i = 1; i < points.length; i++) {
      var last = kept[kept.length - 1];
      var dx = points[i][0] - last[0], dy = points[i][1] - last[1];
      if (dx * dx + dy * dy > 1e-8) kept.push(points[i]);
    }
    var cap = maxVertices || 24;
    while (kept.length > cap) {
      var thinned = [];
      for (var j = 0; j < kept.length; j += 2) thinned.push(kept[j]);
      if (thinned.length < 3) break;
      kept = thinned;
    }
    return kept;
  }

  function formatKm(km) {
    if (!isFinite(km)) return '';
    return (km < 10 ? km.toFixed(1) : String(Math.round(km))) + ' km';
  }

  return {
    haversineKm: haversineKm,
    pointInPolygon: pointInPolygon,
    polygonCentroid: polygonCentroid,
    withDistances: withDistances,
    withinRadius: withinRadius,
    insidePolygon: insidePolygon,
    nearestClinic: nearestClinic,
    simplifyPolygon: simplifyPolygon,
    formatKm: formatKm
  };
});
