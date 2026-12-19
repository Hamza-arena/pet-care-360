/* Find a Clinic: list-first discovery with MapLibre + OpenFreeMap.
   The list works without the map; location is used only on button tap
   and is never sent to the server. */
(function () {
  'use strict';

  var cards = Array.prototype.slice.call(document.querySelectorAll('[data-clinic-card]'));
  var searchInput = document.getElementById('clinicSearch');
  var resultCount = document.getElementById('resultCount');
  var emptyState = document.getElementById('clinicEmpty');
  var activeFilters = new Set();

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
    if (open === 0 && close === 24) return true;
    return hour >= open && hour < close;
  }

  function matches(card) {
    var q = (searchInput.value || '').trim().toLowerCase();
    if (q) {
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

  var markers = {}; // slug -> marker, filled when map loads

  function applyFilters() {
    var visible = 0;
    cards.forEach(function (card) {
      var show = matches(card);
      card.hidden = !show;
      var badge = card.querySelector('[data-open-badge]');
      if (badge) badge.hidden = !isOpenNow(card);
      if (show) visible += 1;
      var titleLink = card.querySelector('.clinic-card-title');
      var slug = titleLink ? titleLink.getAttribute('href').split('/').pop() : null;
      if (slug && markers[slug]) {
        markers[slug].getElement().style.display = show ? '' : 'none';
      }
    });
    resultCount.textContent = visible + (visible === 1 ? ' clinic' : ' clinics');
    emptyState.hidden = visible !== 0;
  }

  searchInput.addEventListener('input', applyFilters);
  document.getElementById('clearFiltersBtn').addEventListener('click', function () {
    searchInput.value = '';
    activeFilters.clear();
    document.querySelectorAll('[data-filter]').forEach(function (btn) {
      btn.classList.remove('active');
      btn.setAttribute('aria-pressed', 'false');
    });
    applyFilters();
  });

  /* Distance from the visitor, computed locally only. */
  function haversineKm(lat1, lng1, lat2, lng2) {
    var rad = Math.PI / 180;
    var dLat = (lat2 - lat1) * rad;
    var dLng = (lng2 - lng1) * rad;
    var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) *
      Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  var locationStatus = document.getElementById('locationStatus');
  document.getElementById('useLocationBtn').addEventListener('click', function () {
    if (!navigator.geolocation) {
      locationStatus.textContent = 'Is browser mein location available nahi — area likh kar search karein.';
      return;
    }
    locationStatus.textContent = 'Location li ja rahi hai…';
    navigator.geolocation.getCurrentPosition(function (pos) {
      var lat = pos.coords.latitude;
      var lng = pos.coords.longitude;
      var list = document.getElementById('clinicList');
      cards.sort(function (a, b) {
        return haversineKm(lat, lng, +a.dataset.lat, +a.dataset.lng) -
               haversineKm(lat, lng, +b.dataset.lat, +b.dataset.lng);
      }).forEach(function (card) {
        var km = haversineKm(lat, lng, +card.dataset.lat, +card.dataset.lng);
        var slot = card.querySelector('[data-distance]');
        if (slot) {
          slot.hidden = false;
          slot.textContent = ' · ' + km.toFixed(1) + ' km away';
        }
        list.appendChild(card);
      });
      locationStatus.textContent = 'Qareeb tareen clinic sab se upar hai.';
      if (window.__pc360Map) {
        window.__pc360Map.flyTo({ center: [lng, lat], zoom: 12 });
      }
    }, function () {
      locationStatus.textContent = 'Location nahi mili — area likh kar search karein.';
    }, { timeout: 8000 });
  });

  /* Map: lazy, failure-tolerant. List remains the source of truth. */
  var mapEl = document.getElementById('clinicMap');
  var fallback = document.getElementById('mapFallback');
  var clinics = [];
  try {
    clinics = JSON.parse(document.getElementById('clinicData').textContent);
  } catch (e) { clinics = []; }

  function showFallback() {
    mapEl.hidden = true;
    fallback.hidden = false;
  }

  if (!window.maplibregl) {
    showFallback();
  } else {
    try {
      var map = new maplibregl.Map({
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
          /* Keep list usable even if tiles fail. */
          fallback.hidden = false;
        }
      });
      clinics.forEach(function (c) {
        var popup = new maplibregl.Popup({ offset: 24 }).setHTML(
          '<strong></strong><br><span class="small"></span><br>' +
          '<a class="small fw-semibold">Profile dekhein</a>'
        );
        var el = popup.getElement();
        popup.on('open', function () {
          var node = popup.getElement();
          node.querySelector('strong').textContent = c.name;
          node.querySelector('span').textContent = c.area + ', ' + c.city + ' · ' + c.hours_label;
          var link = node.querySelector('a');
          link.href = '/clinics/' + c.slug;
          document.querySelectorAll('.clinic-card.is-selected').forEach(function (card) {
            card.classList.remove('is-selected');
          });
          document.querySelectorAll('.clinic-marker-selected').forEach(function (markerEl) {
            markerEl.classList.remove('clinic-marker-selected');
          });
          var marker = markers[c.slug];
          if (marker) marker.getElement().classList.add('clinic-marker-selected');
          cards.forEach(function (card) {
            var title = card.querySelector('.clinic-card-title');
            if (title && title.getAttribute('href').split('/').pop() === c.slug) {
              card.classList.add('is-selected');
            }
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

  applyFilters();
})();
