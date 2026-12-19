/* Clinic map shared by the landing page (embedded section) and the
   full /find-a-clinic page: one data source, one logic.
   Free map API: MapLibre GL (vendored) + OpenFreeMap vector tiles
   (https://tiles.openfreemap.org) — free, no API key, commercial use
   allowed, no per-request billing, unlike MapTiler/Google. If tiles
   fail, the list/search still work and a fallback note shows.
   Full page adds Rightmove-style draw-a-search + radius fallback;
   those elements are optional here so the landing embed stays lean.
   Location is used only on button tap and is never sent to the server. */
(function () {
  'use strict';

  var core = window.PC360FindClinic || {};
  var cards = Array.prototype.slice.call(document.querySelectorAll('[data-clinic-card]'));
  function $(id) { return document.getElementById(id); }
  var searchInput = $('clinicSearch');
  var resultCount = $('resultCount');
  var emptyState = $('clinicEmpty');
  var fallbackPanel = $('nearestFallback');
  var fullMapLink = $('fullMapLink');
  var fullMapBase = fullMapLink ? fullMapLink.getAttribute('href') : null;
  var activeFilters = new Set();
  var selectedSpecies = '';
  function pinIconFor(c) {
    if (!mapEl) return '';
    if (c.emergency_24_7 && mapEl.dataset.emergencyIcon) return mapEl.dataset.emergencyIcon;
    if (selectedSpecies === 'cat' && mapEl.dataset.catIcon) return mapEl.dataset.catIcon;
    if (selectedSpecies === 'dog' && mapEl.dataset.dogIcon) return mapEl.dataset.dogIcon;
    if (c.species_served === 'cats' && mapEl.dataset.catIcon) return mapEl.dataset.catIcon;
    if (c.species_served === 'dogs' && mapEl.dataset.dogIcon) return mapEl.dataset.dogIcon;
    return mapEl.dataset.pinIcon || '';
  }
  function refreshPinIcons() {
    clinics.forEach(function (c) {
      var marker = markers[c.slug];
      if (!marker) return;
      var img = marker.getElement().querySelector('.clinic-pin-img');
      if (img) img.src = pinIconFor(c);
    });
  }
  document.querySelectorAll('[data-species]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      selectedSpecies = btn.dataset.species;
      document.querySelectorAll('[data-species]').forEach(function (b) {
        var on = b === btn;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      refreshPinIcons();
      if (typeof applyFilters === 'function') applyFilters();
    });
  });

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
    if (selectedSpecies) {
      var served = card.dataset.species || 'both';
      var want = selectedSpecies === 'cat' ? 'cats' : 'dogs';
      if (served !== 'both' && served !== want) return false;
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
    if (resultCount) resultCount.textContent = label;
    updateFullMapLink();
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
    if (visible !== 0 || !geoActive || !fallbackPanel) {
      if (emptyState) emptyState.hidden = visible !== 0;
      if (fallbackPanel) fallbackPanel.hidden = true;
      return;
    }
    var origin = center || core.polygonCentroid(drawnPolygon);
    var pool = cards
      .filter(function (card) { return baseMatches(card, !!matchedArea()); })
      .map(function (card) { return clinicBySlug[card.dataset.slug]; })
      .filter(Boolean);
    var nearest = origin ? core.nearestClinic(pool, origin, null) : null;
    if (!nearest) {
      if (emptyState) emptyState.hidden = false;
      fallbackPanel.hidden = true;
      return;
    }
    if (emptyState) emptyState.hidden = true;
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

  var pendingFly = null;
  function flyToCenter(zoom) {
    if (!center) return;
    if (map) map.flyTo({ center: [center.lng, center.lat], zoom: zoom || 12.5 });
    else pendingFly = zoom || 12.5;
  }

  function updateFullMapLink() {
    if (!fullMapLink || !fullMapBase) return;
    var params = [];
    var q = (searchInput.value || '').trim();
    if (q) params.push('q=' + encodeURIComponent(q));
    if (activeFilters.has('emergency')) params.push('filter=emergency');
    fullMapLink.href = fullMapBase + (params.length ? '?' + params.join('&') : '');
  }

  searchInput.addEventListener('input', function () {
    var area = matchedArea();
    if (area) {
      center = { lat: area.lat, lng: area.lng, label: area.name, city: area.city };
      sortByDistance();
      flyToCenter();
    }
    var heroInput = $('homeAreaSearch');
    if (heroInput && heroInput.value !== searchInput.value) {
      heroInput.value = searchInput.value;
    }
    applyFilters();
  });

  /* Landing hero search/chips drive the embedded map on the same page. */
  function scrollToMapSection() {
    var section = $('clinic-map-section');
    if (section) section.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  function setSearch(value) {
    searchInput.value = value;
    searchInput.dispatchEvent(new Event('input', { bubbles: true }));
  }
  var heroForm = $('homeSearchForm');
  if (heroForm) {
    heroForm.addEventListener('submit', function (event) {
      event.preventDefault();
      setSearch(($('homeAreaSearch') || {}).value || '');
      scrollToMapSection();
    });
    $('homeAreaSearch').addEventListener('input', function () {
      setSearch(this.value);
    });
  }
  document.querySelectorAll('[data-home-area]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      setSearch(btn.dataset.homeArea);
      scrollToMapSection();
    });
  });
  document.querySelectorAll('[data-home-filter]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var chip = document.querySelector('[data-filter="' + btn.dataset.homeFilter + '"]');
      if (chip && !activeFilters.has(btn.dataset.homeFilter)) chip.click();
      scrollToMapSection();
    });
  });

  var clearFiltersBtn = $('clearFiltersBtn');
  if (clearFiltersBtn) clearFiltersBtn.addEventListener('click', clearAll);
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
  var radiusStatus = $('radiusStatus');
  function setRadius(km) {
    radiusKm = km;
    document.querySelectorAll('.radius-chip').forEach(function (btn) {
      var value = btn.dataset.radius === '' ? null : parseFloat(btn.dataset.radius);
      var active = value === km;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (!radiusStatus) return;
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
  var showAllBtn = $('showAllBtn');
  if (showAllBtn) showAllBtn.addEventListener('click', function () {
    setRadius(null);
    clearDrawnArea();
    applyFilters();
  });
  var nearestCityBtn = $('nearestCityBtn');
  if (nearestCityBtn) nearestCityBtn.addEventListener('click', function () {
    var city = this.dataset.city;
    if (!city) return;
    searchInput.value = city;
    setRadius(null);
    clearDrawnArea();
    applyFilters();
  });

  /* ---------- user location (local only, never sent) ---------- */
  var locationStatus = $('locationStatus');
  var useLocationBtn = $('useLocationBtn');
  if (useLocationBtn) useLocationBtn.addEventListener('click', function () {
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
  var mapEl = $('clinicMap');
  var fallback = $('mapFallback');
  var drawBtn = $('drawAreaBtn');
  var drawInstruction = $('drawInstruction');
  var drawActions = $('drawActions');
  var editBtn = $('editAreaBtn');
  var overlay = $('drawOverlay');
  var overlayPolygon = $('drawPolygon');
  var overlayLine = $('drawLine');

  /* SVG elements don't reflect the hidden property; toggle attribute. */
  function showOverlay(show) {
    if (!overlay) return;
    if (show) overlay.removeAttribute('hidden');
    else overlay.setAttribute('hidden', '');
  }

  var map = null;
  var drawing = false;
  var editing = false;
  var tracePoints = [];
  var vertexMarkers = [];

  function renderPolygon() {
    if (!overlayPolygon) return;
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
    if (!overlayLine) return;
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
    if (!map || !drawBtn) return;
    stopEditing();
    drawing = true;
    tracePoints = [];
    drawBtn.classList.add('active');
    drawBtn.setAttribute('aria-pressed', 'true');
    if (drawInstruction) drawInstruction.hidden = false;
    if (drawActions) drawActions.hidden = true;
    mapEl.classList.add('is-drawing');
    setMapGestures(false);
  }

  function stopDrawing() {
    drawing = false;
    tracePoints = [];
    if (overlayLine) overlayLine.setAttribute('points', '');
    if (drawBtn) {
      drawBtn.classList.remove('active');
      drawBtn.setAttribute('aria-pressed', 'false');
    }
    if (drawInstruction) drawInstruction.hidden = true;
    mapEl.classList.remove('is-drawing');
    setMapGestures(true);
    renderPolygon();
  }

  function finishDrawing() {
    var polygon = core.simplifyPolygon(tracePoints, 24);
    stopDrawing();
    if (polygon.length >= 3) {
      drawnPolygon = polygon;
      if (drawActions) drawActions.hidden = false;
      renderPolygon();
      applyFilters();
    }
  }

  function clearDrawnArea() {
    drawnPolygon = null;
    stopEditing();
    if (drawActions) drawActions.hidden = true;
    if (overlayPolygon) overlayPolygon.setAttribute('points', '');
    if (!drawing) showOverlay(false);
  }

  function stopEditing() {
    editing = false;
    if (editBtn) {
      editBtn.classList.remove('active');
      editBtn.setAttribute('aria-pressed', 'false');
    }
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

  if (drawBtn) drawBtn.addEventListener('click', function () {
    if (!map) return;
    drawing ? stopDrawing() : startDrawing();
  });
  var drawAgainBtn = $('drawAgainBtn');
  if (drawAgainBtn) drawAgainBtn.addEventListener('click', function () {
    clearDrawnArea();
    applyFilters();
    startDrawing();
  });
  var clearAreaBtn = $('clearAreaBtn');
  if (clearAreaBtn) clearAreaBtn.addEventListener('click', function () {
    clearDrawnArea();
    applyFilters();
  });
  if (editBtn) editBtn.addEventListener('click', function () {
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
    if (mapEl) mapEl.hidden = true;
    if (fallback) fallback.hidden = false;
    if (drawBtn) {
      drawBtn.disabled = true;
      drawBtn.title = 'Map load ho to area draw kar sakte hain';
    }
  }

  /* Card <-> pin sync: selecting either highlights both (coral). */
  function selectClinic(slug, openPopup) {
    document.querySelectorAll('.clinic-card.is-selected').forEach(function (card) {
      card.classList.remove('is-selected');
    });
    document.querySelectorAll('.clinic-marker-selected').forEach(function (markerEl) {
      markerEl.classList.remove('clinic-marker-selected');
    });
    var marker = markers[slug];
    if (marker) marker.getElement().classList.add('clinic-marker-selected');
    cards.forEach(function (card) {
      if (card.dataset.slug === slug) {
        card.classList.add('is-selected');
        var list = card.parentElement;
        if (list && list.scrollHeight > list.clientHeight) {
          list.scrollTo({ top: card.offsetTop - list.offsetTop - 8, behavior: 'smooth' });
        }
      }
    });
    if (openPopup && marker && !marker.getPopup().isOpen()) {
      marker.togglePopup();
    }
  }
  cards.forEach(function (card) {
    card.addEventListener('click', function (event) {
      if (event.target.closest('a, button')) return;
      initMap();
      selectClinic(card.dataset.slug, true);
      var c = clinicBySlug[card.dataset.slug];
      if (c && map) map.flyTo({ center: [c.lng, c.lat], zoom: Math.max(map.getZoom(), 12) });
    });
  });

  function popupNode(c) {
    var node = document.createElement('div');
    node.className = 'clinic-popup';
    var hospitalIcon = mapEl && mapEl.dataset.hospitalIcon;
    if (hospitalIcon) {
      var art = document.createElement('img');
      art.src = hospitalIcon;
      art.alt = '';
      art.className = 'clinic-popup-hospital';
      node.appendChild(art);
    }
    var badgeRow = document.createElement('div');
    badgeRow.className = 'clinic-popup-badges';
    [['grooming', 'Grooming'], ['vaccination', 'Vaccination']].forEach(function (pair) {
      var icon = mapEl && mapEl.dataset[pair[0] + 'Icon'];
      var has = (c.services || []).some(function (s) {
        return String(s).toLowerCase().indexOf(pair[0]) !== -1;
      });
      if (icon && has) {
        var badge = document.createElement('img');
        badge.src = icon; badge.alt = pair[1]; badge.title = pair[1];
        badgeRow.appendChild(badge);
      }
    });
    if (badgeRow.children.length) node.appendChild(badgeRow);
    var title = document.createElement('strong');
    title.textContent = c.name;
    node.appendChild(title);
    var meta = document.createElement('div');
    meta.className = 'small text-muted';
    meta.textContent = c.area + ', ' + c.city + ' \u00b7 ' + c.hours_label +
      (c.is_demo ? ' \u00b7 Demo listing' : '');
    node.appendChild(meta);
    var actions = document.createElement('div');
    actions.className = 'd-flex flex-wrap gap-1 mt-2';
    if (c.bookable) {
      var book = document.createElement('a');
      book.className = 'btn btn-book-coral btn-sm';
      book.href = c.book_url || '/appointments/new';
      book.textContent = 'Book';
      actions.appendChild(book);
    }
    if (c.phone) {
      var call = document.createElement('a');
      call.className = 'btn btn-mint-outline btn-sm';
      call.href = 'tel:' + c.phone;
      call.textContent = 'Call';
      actions.appendChild(call);
      var wa = document.createElement('a');
      wa.className = 'btn btn-mint-outline btn-sm';
      wa.href = 'https://wa.me/' + c.phone.replace(/[^0-9]/g, '') +
        '?text=' + encodeURIComponent('Assalam-o-Alaikum, mujhe ' + c.name + ' mein appointment chahiye. [MAP]');
      wa.target = '_blank';
      wa.rel = 'noopener';
      wa.textContent = 'WhatsApp';
      actions.appendChild(wa);
    }
    var profile = document.createElement('a');
    profile.className = 'btn btn-mint-outline btn-sm';
    profile.href = '/clinics/' + c.slug;
    profile.textContent = 'Profile dekhein';
    actions.appendChild(profile);
    node.appendChild(actions);
    return node;
  }

  var mapInitialised = false;
  function initMap() {
    if (mapInitialised || !mapEl) return;
    mapInitialised = true;
    if (!window.maplibregl) { showFallback(); return; }
    try {
      map = new maplibregl.Map({
        container: 'clinicMap',
        /* Free map API: OpenFreeMap tiles, no key required. */
        style: 'https://tiles.openfreemap.org/styles/liberty',
        center: center ? [center.lng, center.lat] : [73.05, 33.68],
        zoom: center ? 12.5 : 10.5,
        pitch: 0,
        attributionControl: { compact: true }
      });
      window.__pc360Map = map;
      var styleLoaded = false;
      map.on('load', function () {
        styleLoaded = true;
        if (fallback) fallback.hidden = true;
        if (pendingFly) { flyToCenter(pendingFly); pendingFly = null; }
      });
      setTimeout(function () {
        if (!styleLoaded && fallback) fallback.hidden = false;
      }, 6000);
      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
      map.on('error', function (e) {
        if (fallback && e && e.error &&
            /style|tile|fetch/i.test(String(e.error.message || ''))) {
          fallback.hidden = false;
        }
      });
      map.on('move', renderPolygon);
      map.on('resize', renderPolygon);


  /* Vet-centre pin: paw print inside a teal teardrop with a small
     medical-cross badge, so clinics read as animal hospitals at a
     glance instead of plain map dots. */
  function clinicPinElement(name, clinic) {
    var el = document.createElement('button');
    el.type = 'button';
    el.className = 'clinic-pin';
    el.setAttribute('aria-label', name);
    var pinIcon = clinic ? pinIconFor(clinic) : (mapEl && mapEl.dataset.pinIcon);
    if (pinIcon) {
      var img = document.createElement('img');
      img.src = pinIcon;
      img.alt = '';
      img.className = 'clinic-pin-img';
      el.appendChild(img);
      return el;
    }
    el.innerHTML =
      '<svg width="38" height="46" viewBox="0 0 38 46" aria-hidden="true">' +
      '<path class="pin-body" d="M19 45C19 45 3 29.5 3 17.5A16 16 0 1 1 35 17.5C35 29.5 19 45 19 45Z"/>' +
      '<g class="pin-paw">' +
      '<ellipse cx="19" cy="23.5" rx="5.4" ry="4.4"/>' +
      '<ellipse cx="11.6" cy="17.6" rx="2.5" ry="3.3" transform="rotate(-18 11.6 17.6)"/>' +
      '<ellipse cx="16.2" cy="14.6" rx="2.6" ry="3.5" transform="rotate(-6 16.2 14.6)"/>' +
      '<ellipse cx="21.8" cy="14.6" rx="2.6" ry="3.5" transform="rotate(6 21.8 14.6)"/>' +
      '<ellipse cx="26.4" cy="17.6" rx="2.5" ry="3.3" transform="rotate(18 26.4 17.6)"/>' +
      '</g>' +
      '<circle class="pin-badge" cx="29.5" cy="8.5" r="6.5"/>' +
      '<path class="pin-cross" d="M28.2 4.8h2.6v2.4h2.4v2.6h-2.4v2.4h-2.6V9.8h-2.4V7.2h2.4Z"/>' +
      '</svg>';
    return el;
  }

      clinics.forEach(function (c) {
        var popup = new maplibregl.Popup({ offset: 24 }).setDOMContent(popupNode(c));
        popup.on('open', function () { selectClinic(c.slug, false); });
        popup.on('close', function () {
          var marker = markers[c.slug];
          if (marker) marker.getElement().classList.remove('clinic-marker-selected');
          document.querySelectorAll('.clinic-card.is-selected').forEach(function (card) {
            card.classList.remove('is-selected');
          });
        });
        markers[c.slug] = new maplibregl.Marker({ element: clinicPinElement(c.name, c), anchor: 'bottom' })
          .setLngLat([c.lng, c.lat])
          .setPopup(popup)
          .addTo(map);
      });
      applyFilters();

      var btn2d = $('map2dBtn');
      var btn3d = $('map3dBtn');
      function setPitch(pitch, activeBtn, otherBtn) {
        map.easeTo({ pitch: pitch, duration: 600 });
        activeBtn.classList.add('active');
        activeBtn.setAttribute('aria-pressed', 'true');
        otherBtn.classList.remove('active');
        otherBtn.setAttribute('aria-pressed', 'false');
      }
      if (btn2d && btn3d) {
        btn2d.addEventListener('click', function () { setPitch(0, btn2d, btn3d); });
        btn3d.addEventListener('click', function () { setPitch(50, btn3d, btn2d); });
      }
    } catch (e) {
      showFallback();
    }
  }

  /* Landing embed lazy-inits near the viewport so the homepage stays
     fast; the full map page initialises immediately. */
  if (mapEl && mapEl.dataset.lazyMap && 'IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      if (entries.some(function (entry) { return entry.isIntersecting; })) {
        observer.disconnect();
        initMap();
      }
    }, { rootMargin: '300px' });
    observer.observe(mapEl);
  } else {
    initMap();
  }

  /* Test/debug hooks (also handy for support): drive draw/radius
     without synthetic pointer events. */
  window.__pc360FindClinic = {
    setPolygon: function (polygon) {
      drawnPolygon = polygon;
      if (drawActions) drawActions.hidden = !polygon;
      renderPolygon();
      applyFilters();
    },
    setCenter: function (lat, lng, label, city) {
      center = { lat: lat, lng: lng, label: label || 'Center', city: city || null };
      sortByDistance();
      applyFilters();
    },
    setRadius: function (km) { setRadius(km); applyFilters(); },
    selectClinic: selectClinic,
    initMap: initMap,
    state: function () {
      return { center: center, radiusKm: radiusKm, polygon: drawnPolygon,
               mapInitialised: mapInitialised };
    }
  };

  var initialArea = matchedArea();
  if (initialArea) {
    center = { lat: initialArea.lat, lng: initialArea.lng, label: initialArea.name, city: initialArea.city };
    sortByDistance();
  }
  applyFilters();

  /* Scroll-reveal: sections and cards fade/slide in as they appear. */
  if ('IntersectionObserver' in window &&
      !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    var revealEls = document.querySelectorAll(
      '.clinic-card, .door-card, .map-shell, .home-map-section, section');
    var revealObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('pc-in');
          revealObs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.08 });
    revealEls.forEach(function (el) {
      el.classList.add('pc-reveal');
      revealObs.observe(el);
    });
  }

  /* Urdu-script toggle for owner-facing headings (Roman Urdu default).
     Choice saved locally; dir flips to rtl for translated headings. */
  var urduBtn = $('urduToggle');
  if (urduBtn) {
    var applyLang = function (ur) {
      document.querySelectorAll('[data-i18n-ur]').forEach(function (el) {
        if (!el.dataset.i18nEn) el.dataset.i18nEn = el.textContent;
        el.textContent = ur ? el.dataset.i18nUr : el.dataset.i18nEn;
        el.setAttribute('dir', ur ? 'rtl' : 'ltr');
        el.setAttribute('lang', ur ? 'ur' : 'en');
      });
      urduBtn.textContent = ur ? 'Roman Urdu mein dekhein' : '\u0627\u0631\u062f\u0648 \u0645\u06cc\u06ba \u062f\u06cc\u06a9\u06be\u06cc\u06ba';
      urduBtn.setAttribute('aria-pressed', ur ? 'true' : 'false');
      try { localStorage.setItem('pc360-lang', ur ? 'ur' : 'roman'); } catch (e) {}
    };
    var saved = null;
    try { saved = localStorage.getItem('pc360-lang'); } catch (e) {}
    if (saved === 'ur') applyLang(true);
    urduBtn.addEventListener('click', function () {
      applyLang(urduBtn.getAttribute('aria-pressed') !== 'true');
    });
  }
})();
