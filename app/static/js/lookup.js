/**
 * PetCare360 Searchable Combobox (Tom Select + /lookup/<kind>)
 * Auto-initializes any <select data-lookup="<kind>"> element.
 */
(function () {
  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function buildOptionHtml(item) {
    var sub = item.sub
      ? '<div class="small text-muted">' + escapeHtml(item.sub) + '</div>'
      : '';
    return '<div><div class="fw-medium">' + escapeHtml(item.text) + '</div>' + sub + '</div>';
  }

  function initLookupElement(el) {
    if (!el || el.tomselect || typeof TomSelect === 'undefined') return;

    var kind = el.getAttribute('data-lookup');
    var mode = el.getAttribute('data-lookup-mode') || 'remote';
    var placeholder = el.getAttribute('data-placeholder') || 'Type to search...';
    var dependsOn = el.getAttribute('data-depends-on');
    var dependsParam = el.getAttribute('data-depends-param') || 'parent_id';
    var allowEmpty = el.getAttribute('data-allow-clear') !== 'false';
    var quickRegisterKind = el.getAttribute('data-quick-register');

    var plugins = {};
    if (allowEmpty) {
      plugins.clear_button = { title: 'Clear selection' };
    }

    var baseConfig = {
      plugins: plugins,
      placeholder: placeholder,
      allowEmptyOption: true,
      maxOptions: 50,
      selectOnTab: true,
      render: {
        option: function (data) {
          return buildOptionHtml(data);
        },
        item: function (data) {
          return '<div>' + escapeHtml(data.text) + '</div>';
        },
        no_results: function () {
          return '<div class="no-results px-3 py-2 text-muted small">No results found</div>';
        },
        loading: function () {
          return '<div class="spinner-border spinner-border-sm text-primary m-2" role="status"><span class="visually-hidden">Loading...</span></div>';
        },
      },
    };

    if (quickRegisterKind && window.PetCareQuickRegister) {
      baseConfig.create = function (input, callback) {
        callback();
        window.PetCareQuickRegister.open({
          mode: quickRegisterKind,
          prefillText: input,
          targetSelect: el,
        });
      };
      baseConfig.render.option_create = function (data, escape) {
        var label = quickRegisterKind === 'owner' ? 'Add new owner' : 'Add new pet';
        return '<div class="create px-3 py-2 fw-semibold" style="color: var(--green-primary);">+ ' + label + ' <strong>\'' + escape(data.input) + '\'</strong></div>';
      };
    }

    if (mode === 'client') {
      var tsClient = new TomSelect(el, baseConfig);
      el._tomSelect = tsClient;
      return;
    }

    var currentPage = 1;
    var hasMore = false;
    var lastQuery = '';

    function buildUrl(query, page) {
      var params = new URLSearchParams();
      params.set('q', query || '');
      params.set('page', String(page || 1));
      if (dependsOn) {
        var parentEl = document.querySelector(dependsOn);
        if (parentEl && parentEl.value) {
          params.set(dependsParam, parentEl.value);
        }
      }
      return '/lookup/' + encodeURIComponent(kind) + '?' + params.toString();
    }

    var tsConfig = Object.assign({}, baseConfig, {
      valueField: 'id',
      labelField: 'text',
      searchField: ['text', 'sub'],
      loadThrottle: 250,
      preload: 'focus',
      shouldLoad: function () {
        return true;
      },
      load: function (query, callback) {
        lastQuery = query || '';
        currentPage = 1;
        fetch(buildUrl(lastQuery, 1), {
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        })
          .then(function (resp) {
            if (!resp.ok) throw new Error('Lookup failed');
            return resp.json();
          })
          .then(function (data) {
            hasMore = Boolean(data.has_more);
            callback(data.results || []);
          })
          .catch(function () {
            callback();
          });
      },
    });

    var ts = new TomSelect(el, tsConfig);
    el._tomSelect = ts;

    // Hydrate pre-selected ID if option exists without readable label
    var selectedVal = el.getAttribute('data-selected-id') || ts.getValue();
    if (selectedVal && selectedVal !== '0') {
      var opt = ts.options[selectedVal];
      if (!opt || !opt.text || opt.text === String(selectedVal)) {
        fetch('/lookup/' + encodeURIComponent(kind) + '?ids=' + encodeURIComponent(selectedVal), {
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (data) {
            if (data && data.results && data.results.length) {
              data.results.forEach(function (item) {
                ts.addOption(item);
              });
              ts.setValue(String(selectedVal), true);
            }
          })
          .catch(function () {});
      }
    }

    // Wire dependent parent field (e.g., breed depends on species)
    if (dependsOn) {
      var parentEl = document.querySelector(dependsOn);
      if (parentEl) {
        parentEl.addEventListener('change', function () {
          ts.clear(true);
          ts.clearOptions();
          ts.load('');
        });
      }
    }
  }

  function initAllLookups(root) {
    var scope = root || document;
    scope.querySelectorAll('select[data-lookup]').forEach(initLookupElement);
  }

  window.PetCareLookup = {
    init: initAllLookups,
    initElement: initLookupElement,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      initAllLookups(document);
    });
  } else {
    initAllLookups(document);
  }
})();
