/* Find a Clinic: list-first discovery with MapLibre + OpenFreeMap.
   Rightmove-style draw-a-search area (freehand polygon), radius search
   (5/10/20 km) with a nearest-clinic fallback instead of a dead empty
   state. The list works without the map; location is used only on
   button tap and is never sent to the server. */
(function () {
  'use strict';

  var core = window.PC360FindClinic || {};
  var cards = Array.prototype.slice.call(document.querySelectorAll('[data-clinic-card]'));
  var searchInput = document.getElementById('clinicSearch');
  var resultCount = document.getElementById('resultCount');
  var emptyState = document.getElementById('clinicEmpty');
  var fallbackPanel = document.getElementById('nearestFallback');
  var activeFilters = new Set();

  var clinics = [];
  var areas = [];
  try { clinics = JSON.parse(document.getElementById('clinicData').textContent); } catch (e) { clinics = []; }
  try { areas = JSON.parse(document.getElementById('areaData').textContent); } catch (e) { areas = []; }
  var clinicBySlug = {};
  clinics.forEach(function (c) { clinicBySlug[c.slug] = c; });

  /* Search centre for radius/distance: gazetteer area, user location,
     or (only when a radius is picked with neither) the map centre. */
  var center = null;        // {lat, lng, label, city}
  var radiusKm = null;      // null = all areas
  var drawnPolygon = null;  // [[lng, lat], ...]

  /* ---------- filters ---------- */
  document.querySelectorAll('[data-filter]').forEach(function (btn) {
    if (btn.getAttribute('aria-pressed') === 'true') {
      activeFilters.add(btn.dataset.filter);
      btn.classList.add('active');
    }
    btn.addEventListener('click', function () {
      var key = btn.dataset.filter;
      if (activeFilters.has(key)) {
        activeFilters.delete(key);
        btn.classList.remove('active');
        btn.setAttribute('aria-pressed', 'false');
      } else {
        activeFilters.add(key);
        btn.classList.add('active');
        btn.setAttribute('aria-pressed', 'true');
      }
      applyFilters();
    });
  });

  function isOpenNow(card) {
    var hour = new Date().getHours();
    var open = parseInt(card.dataset.openHour, 10);
    var close = parseInt(card.dataset.closeHour, 10);
    if (isNaN(open) || isNaN(close)) return false;
    if (open === 0 && close === 24) return true;
    return hour >= open && hour < close;
  }

  function matchedArea() {
    var q = (searchInput.value || '').trim().toLowerCase();
    if (!q) return null;
    for (var i = 0; i < areas.length; i++) {
      if (areas[i].name.toLowerCase() === q) return areas[i];
    }
    return null;
  }

  /* Text + chip filters only (no geo). `ignoreSearch` is used for the
     nearest fallback when the search text is just an area name. */
  function baseMatches(card, ignoreSearch) {
    var q = (searchInput.value || '').trim().toLowerCase();
    if (q && !ignoreSearch) {
      var haystack = [card.dataset.name, card.dataset.area, card.dataset.city].join(' ');
      if (haystack.indexOf(q) === -1) return false;
    }
    var services = card.dataset.services || '';
    for (var key of activeFilters) {
      if (key === 'open-now' && !isOpenNow(card)) return false;
      if (key === 'emergency' && card.dataset.emergency !== '1') return false;
      if (['vaccination', 'surgery', 'grooming'].indexOf(key) !== -1 &&
          services.indexOf(key) === -1) return false;
    }
    return true;
  }

  function geoMatches(card) {
    var lat = parseFloat(card.dataset.lat);
    var lng = parseFloat(card.dataset.lng);
    if (drawnPolygon && !core.pointInPolygon(lng, lat, drawnPolygon)) return false;
    if (radiusKm != null && center &&
        core.haversineKm(center.lat, center.lng, lat, lng) > radiusKm) return false;
    return true;
  }

  var markers = {}; // slug -> marker, filled when map loads

  function updateDistances() {
    cards.forEach(function (card) {
      var slot = card.querySelector('[data-distance]');
      if (!slot) return;
      if (!center) { slot.hidden = true; return; }
      var km = core.haversineKm(center.lat, center.lng,
        parseFloat(card.dataset.lat), parseFloat(card.dataset.lng));
      slot.hidden = false;
      slot.textContent = ' · ' + core.formatKm(km) + ' away';
    });
  }

  function sortByDistance() {
    if (!center) return;
    var list = document.getElementById('clinicList');
    cards.sort(function (a, b) {
      return core.haversineKm(center.lat, center.lng, +a.dataset.lat, +a.dataset.lng) -
             core.haversineKm(center.lat, center.lng, +b.dataset.lat, +b.dataset.lng);
    }).forEach(function (card) { list.appendChild(card); });
  }

  function applyFilters() {
    var visible = 0;
    cards.forEach(function (card) {
      var show = baseMatches(card, false) && geoMatches(card);
      card.hidden = !show;
      var badge = card.querySelector('[data-open-badge]');
      if (badge) badge.hidden = !isOpenNow(card);
      if (show) visible += 1;
      var slug = card.dataset.slug;
      if (slug && markers[slug]) {
        markers[slug].getElement().style.display = show ? '' : 'none';
      }
    });
    var label = 'Showing ' + visible + ' out of ' + cards.length + ' clinics';
    resultCount.textContent = label;
    var pill = document.getElementById('mapCountPill');
    if (pill) {
      pill.textContent = label;
      pill.hidden = !(drawnPolygon || radiusKm != null);
    }
    updateDistances();
    updateEmptyStates(visible);
  }

  /* No-result handling: with a radius/drawn area active, never a dead
     end — name the nearest clinic, its exact distance, and offer to
     widen the search or jump to its city. */
  function updateEmptyStates(visible) {
    var geoActive = drawnPolygon || radiusKm != null;
    if (visible !== 0 || !geoActive) {
      emptyState.hidden = visible !== 0;
      fallbackPanel.hidden = true;
      return;
    }
    var origin = center || core.polygonCentroid(drawnPolygon);
    var pool = cards
      .filter(function (card) { return baseMatches(card, !!matchedArea()); })
      .map(function (card) { return clinicBySlug[card.dataset.slug]; })
      .filter(Boolean);
    var nearest = origin ? core.nearestClinic(pool, origin, null) : null;
    if (!nearest) {
      emptyState.hidden = false;
      fallbackPanel.hidden = true;
      return;
    }
    emptyState.hidden = true;
    fallbackPanel.hidden = false;
    var where = radiusKm != null
      ? radiusKm + ' km ke andar'
      : 'draw kiye hue area mein';
    document.getElementById('nearestTitle').textContent =
      where + ' koi clinic nahi mili';
    document.getElementById('nearestText').textContent =
      'Sab se qareebi clinic yahan se ' + core.formatKm(nearest.distance_km) +
      ' door hai — ' + nearest.name + ', ' + nearest.city + '.';
    document.getElementById('nearestMeta').textContent =
      (nearest.is_demo ? 'Ye demo listing hai. ' : '') +
      'Radius barha kar ya sab clinics dekh kar aage barhein.';
    var cityBtn = document.getElementById('nearestCityBtn');
    var originCity = center && center.city;
    if (nearest.city && originCity &&
        nearest.city.toLowerCase() !== originCity.toLowerCase()) {
      cityBtn.hidden = false;
      cityBtn.textContent = nearest.city + ' mein clinics hain — wahan dekhein';
      cityBtn.dataset.city = nearest.city;
    } else {
      cityBtn.hidden = true;
    }
  }

  searchInput.addEventListener('input', function () {
    var area = matchedArea();
    if (area) {
      center = { lat: area.lat, lng: area.lng, label: area.name, city: area.city };
      sortByDistance();
    }
    applyFilters();
  });

  document.getElementById('clearFiltersBtn').addEventListener('click', clearAll);
  function clearAll() {
    searchInput.value = '';
    activeFilters.clear();
    document.querySelectorAll('[data-filter]').forEach(function (btn) {
      btn.classList.remove('active');
      btn.setAttribute('aria-pressed', 'false');
    });
    setRadius(null);
    clearDrawnArea();
    applyFilters();
  }

  /* ---------- radius ---------- */
  var radiusStatus = document.getElementById('radiusStatus');
  function setRadius(km) {
    radiusKm = km;
    document.querySelectorAll('.radius-chip').forEach(function (btn) {
      var value = btn.dataset.radius === '' ? null : parseFloat(btn.dataset.radius);
      var active = value === km;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (km == null) {
      radiusStatus.textContent = 'Area search karein ya location use karein, phir radius chunein.';
    } else if (center) {
      radiusStatus.textContent = center.label + ' se ' + km + ' km ke andar ki clinics.';
    } else {
      radiusStatus.textContent = 'Map ke center se ' + km + ' km ke andar ki clinics.';
    }
  }

  document.querySelectorAll('.radius-chip').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var km = btn.dataset.radius === '' ? null : parseFloat(btn.dataset.radius);
      if (km != null && !center) {
        var area = matchedArea();
        if (area) {
          center = { lat: area.lat, lng: area.lng, label: area.name, city: area.city };
        } else if (window.__pc360Map) {
          var c = window.__pc360Map.getCenter();
          center = { lat: c.lat, lng: c.lng, label: 'Map center', city: null };
        } else {
          center = { lat: 33.68, lng: 73.05, label: 'Islamabad', city: 'Islamabad' };
        }
        sortByDistance();
      }
      setRadius(km);
      applyFilters();
    });
  });

  document.querySelectorAll('[data-expand-radius]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (!center) {
        var centroid = core.polygonCentroid(drawnPolygon);
        if (centroid) center = { lat: centroid.lat, lng: centroid.lng, label: 'Drawn area', city: null };
      }
      clearDrawnArea();
      setRadius(parseFloat(btn.dataset.expandRadius));
      sortByDistance();
      applyFilters();
    });
  });
  document.getElementById('showAllBtn').addEventListener('click', function () {
    setRadius(null);
    clearDrawnArea();
    applyFilters();
  });
  document.getElementById('nearestCityBtn').addEventListener('click', function () {
    var city = this.dataset.city;
    if (!city) return;
    searchInput.value = city;
    setRadius(null);
    clearDrawnArea();
    applyFilters();
  });

  /* ---------- user location (local only, never sent) ---------- */
  var locationStatus = document.getElementById('locationStatus');
  document.getElementById('useLocationBtn').addEventListener('click', function () {
    if (!navigator.geolocation) {
      locationStatus.textContent = 'Is browser mein location available nahi — area likh kar search karein.';
      return;
    }
    locationStatus.textContent = 'Location li ja rahi hai…';
    navigator.geolocation.getCurrentPosition(function (pos) {
      center = {
        lat: pos.coords.latitude, lng: pos.coords.longitude,
        label: 'Aap ki location', city: null
      };
      sortByDistance();
      locationStatus.textContent = 'Qareeb tareen clinic sab se upar hai.';
      if (radiusKm != null) setRadius(radiusKm);
      if (window.__pc360Map) {
        window.__pc360Map.flyTo({ center: [center.lng, center.lat], zoom: 12 });
      }
      applyFilters();
    }, function () {
      locationStatus.textContent = 'Location nahi mili — area likh kar search karein.';
    }, { timeout: 8000 });
  });

  /* ---------- map + draw-a-search ---------- */
  var mapEl = document.getElementById('clinicMap');
  var fallback = document.getElementById('mapFallback');
  var drawBtn = document.getElementById('drawAreaBtn');
  var drawInstruction = document.getElementById('drawInstruction');
  var drawActions = document.getElementById('drawActions');
  var editBtn = document.getElementById('editAreaBtn');
  var overlay = document.getElementById('drawOverlay');
  var overlayPolygon = document.getElementById('drawPolygon');
  var overlayLine = document.getElementById('drawLine');

  /* SVG elements don't reflect the hidden property; toggle attribute. */
  function showOverlay(show) {
    if (show) overlay.removeAttribute('hidden');
    else overlay.setAttribute('hidden', '');
  }

  var map = null;
  var drawing = false;
  var editing = false;
  var tracePoints = [];
  var vertexMarkers = [];

  function renderPolygon() {
    if (!map || !drawnPolygon || drawnPolygon.length < 3) {
      showOverlay(drawing);
      overlayPolygon.setAttribute('points', '');
      return;
    }
    var pts = drawnPolygon.map(function (p) {
      var px = map.project(p);
      return px.x.toFixed(1) + ',' + px.y.toFixed(1);
    }).join(' ');
    showOverlay(true);
    overlay.setAttribute('viewBox', '0 0 ' + mapEl.clientWidth + ' ' + mapEl.clientHeight);
    overlayPolygon.setAttribute('points', pts);
  }

  function renderTrace() {
    if (!map || tracePoints.length < 2) {
      overlayLine.setAttribute('points', '');
      return;
    }
    showOverlay(true);
    overlay.setAttribute('viewBox', '0 0 ' + mapEl.clientWidth + ' ' + mapEl.clientHeight);
    overlayLine.setAttribute('points', tracePoints.map(function (p) {
      var px = map.project(p);
      return px.x.toFixed(1) + ',' + px.y.toFixed(1);
    }).join(' '));
  }

  function setMapGestures(enabled) {
    if (!map) return;
    ['dragPan', 'scrollZoom', 'touchZoomRotate', 'doubleClickZoom', 'dragRotate']
      .forEach(function (name) {
        if (map[name]) enabled ? map[name].enable() : map[name].disable();
      });
  }

  function startDrawing() {
    if (!map) return;
    stopEditing();
    drawing = true;
    tracePoints = [];
    drawBtn.classList.add('active');
    drawBtn.setAttribute('aria-pressed', 'true');
    drawInstruction.hidden = false;
    drawActions.hidden = true;
    mapEl.classList.add('is-drawing');
    setMapGestures(false);
  }

  function stopDrawing() {
    drawing = false;
    tracePoints = [];
    overlayLine.setAttribute('points', '');
    drawBtn.classList.remove('active');
    drawBtn.setAttribute('aria-pressed', 'false');
    drawInstruction.hidden = true;
    mapEl.classList.remove('is-drawing');
    setMapGestures(true);
    renderPolygon();
  }

  function finishDrawing() {
    var polygon = core.simplifyPolygon(tracePoints, 24);
    stopDrawing();
    if (polygon.length >= 3) {
      drawnPolygon = polygon;
      drawActions.hidden = false;
      renderPolygon();
      applyFilters();
    }
  }

  function clearDrawnArea() {
    drawnPolygon = null;
    stopEditing();
    drawActions.hidden = true;
    overlayPolygon.setAttribute('points', '');
    if (!drawing) showOverlay(false);
  }

  function stopEditing() {
    editing = false;
    editBtn.classList.remove('active');
    editBtn.setAttribute('aria-pressed', 'false');
    vertexMarkers.forEach(function (m) { m.remove(); });
    vertexMarkers = [];
  }

  function startEditing() {
    if (!map || !drawnPolygon) return;
    editing = true;
    editBtn.classList.add('active');
    editBtn.setAttribute('aria-pressed', 'true');
    drawnPolygon.forEach(function (point, index) {
      var el = document.createElement('button');
      el.type = 'button';
      el.className = 'draw-vertex';
      el.setAttribute('aria-label', 'Area point ' + (index + 1) + ' — drag to reshape');
      var marker = new maplibregl.Marker({ element: el, draggable: true })
        .setLngLat(point)
        .addTo(map);
      marker.on('drag', function () {
        var ll = marker.getLngLat();
        drawnPolygon[index] = [ll.lng, ll.lat];
        renderPolygon();
      });
      marker.on('dragend', applyFilters);
      vertexMarkers.push(marker);
    });
  }

  drawBtn.addEventListener('click', function () {
    if (!map) return;
    drawing ? stopDrawing() : startDrawing();
  });
  document.getElementById('drawAgainBtn').addEventListener('click', function () {
    clearDrawnArea();
    applyFilters();
    startDrawing();
  });
  document.getElementById('clearAreaBtn').addEventListener('click', function () {
    clearDrawnArea();
    applyFilters();
  });
  editBtn.addEventListener('click', function () {
    editing ? stopEditing() : startEditing();
  });

  function pointerLngLat(event) {
    var rect = mapEl.getBoundingClientRect();
    return map.unproject([event.clientX - rect.left, event.clientY - rect.top]);
  }

  mapEl.addEventListener('pointerdown', function (event) {
    if (!drawing || !map) return;
    event.preventDefault();
    mapEl.setPointerCapture(event.pointerId);
    var ll = pointerLngLat(event);
    tracePoints = [[ll.lng, ll.lat]];
    renderTrace();
  });
  mapEl.addEventListener('pointermove', function (event) {
    if (!drawing || !tracePoints.length) return;
    event.preventDefault();
    var ll = pointerLngLat(event);
    tracePoints.push([ll.lng, ll.lat]);
    renderTrace();
  });
  mapEl.addEventListener('pointerup', function (event) {
    if (!drawing || !tracePoints.length) return;
    event.preventDefault();
    finishDrawing();
  });
  mapEl.addEventListener('pointercancel', function () {
    if (drawing) stopDrawing();
  });

  function showFallback() {
    mapEl.hidden = true;
    fallback.hidden = false;
    drawBtn.disabled = true;
    drawBtn.title = 'Map load ho to area draw kar sakte hain';
  }

  if (!window.maplibregl) {
    showFallback();
  } else {
    try {
      map = new maplibregl.Map({
        container: 'clinicMap',
        style: 'https://tiles.openfreemap.org/styles/liberty',
        center: [73.05, 33.68],
        zoom: 10.5,
        pitch: 0,
        attributionControl: { compact: true }
      });
      window.__pc360Map = map;
      var styleLoaded = false;
      map.on('load', function () { styleLoaded = true; fallback.hidden = true; });
      setTimeout(function () { if (!styleLoaded) fallback.hidden = false; }, 6000);
      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
      map.on('error', function (e) {
        if (e && e.error && /style|tile|fetch/i.test(String(e.error.message || ''))) {
          fallback.hidden = false;
        }
      });
      map.on('move', renderPolygon);
      map.on('resize', renderPolygon);

      clinics.forEach(function (c) {
        var popup = new maplibregl.Popup({ offset: 24 }).setHTML(
          '<strong></strong><br><span class="small"></span><br>' +
          '<a class="small fw-semibold">Profile dekhein</a>'
        );
        popup.on('open', function () {
          var node = popup.getElement();
          node.querySelector('strong').textContent = c.name;
          node.querySelector('span').textContent = c.area + ', ' + c.city + ' · ' + c.hours_label;
          node.querySelector('a').href = '/clinics/' + c.slug;
          document.querySelectorAll('.clinic-card.is-selected').forEach(function (card) {
            card.classList.remove('is-selected');
          });
          document.querySelectorAll('.clinic-marker-selected').forEach(function (markerEl) {
            markerEl.classList.remove('clinic-marker-selected');
          });
          var marker = markers[c.slug];
          if (marker) marker.getElement().classList.add('clinic-marker-selected');
          cards.forEach(function (card) {
            if (card.dataset.slug === c.slug) card.classList.add('is-selected');
          });
        });
        popup.on('close', function () {
          var marker = markers[c.slug];
          if (marker) marker.getElement().classList.remove('clinic-marker-selected');
          document.querySelectorAll('.clinic-card.is-selected').forEach(function (card) {
            card.classList.remove('is-selected');
          });
        });
        markers[c.slug] = new maplibregl.Marker({ color: '#0B6B5C' })
          .setLngLat([c.lng, c.lat])
          .setPopup(popup)
          .addTo(map);
      });

      var btn2d = document.getElementById('map2dBtn');
      var btn3d = document.getElementById('map3dBtn');
      function setPitch(pitch, activeBtn, otherBtn) {
        map.easeTo({ pitch: pitch, duration: 600 });
        activeBtn.classList.add('active');
        activeBtn.setAttribute('aria-pressed', 'true');
        otherBtn.classList.remove('active');
        otherBtn.setAttribute('aria-pressed', 'false');
      }
      btn2d.addEventListener('click', function () { setPitch(0, btn2d, btn3d); });
      btn3d.addEventListener('click', function () { setPitch(50, btn3d, btn2d); });
    } catch (e) {
      showFallback();
    }
  }

  /* Test/debug hooks (also handy for support): drive draw/radius
     without synthetic pointer events. */
  window.__pc360FindClinic = {
    setPolygon: function (polygon) {
      drawnPolygon = polygon;
      drawActions.hidden = !polygon;
      renderPolygon();
      applyFilters();
    },
    setCenter: function (lat, lng, label, city) {
      center = { lat: lat, lng: lng, label: label || 'Center', city: city || null };
      sortByDistance();
      applyFilters();
    },
    setRadius: function (km) { setRadius(km); applyFilters(); },
    state: function () {
      return { center: center, radiusKm: radiusKm, polygon: drawnPolygon };
    }
  };

  var initialArea = matchedArea();
  if (initialArea) {
    center = { lat: initialArea.lat, lng: initialArea.lng, label: initialArea.name, city: initialArea.city };
    sortByDistance();
  }
  applyFilters();
})();
