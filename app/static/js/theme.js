/* PetCare360 dark/light toggle. Initial theme is set pre-paint by the
   inline script in base.html; this wires the toggle buttons and keeps
   the choice in localStorage ('pc360.theme'). */
(function () {
  var KEY = 'pc360.theme';
  function current() {
    return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  }
  function apply(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.setAttribute('data-bs-theme', theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#0A140F' : '#145C3D');
    document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      btn.setAttribute('title', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      btn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    });
  }
  apply(current());
  document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var next = current() === 'dark' ? 'light' : 'dark';
      apply(next);
      try { window.localStorage.setItem(KEY, next); } catch (e) {}
    });
  });
  // Follow OS changes only while the user has not chosen manually.
  try {
    var mq = window.matchMedia('(prefers-color-scheme: dark)');
    mq.addEventListener('change', function (e) {
      if (!window.localStorage.getItem(KEY)) apply(e.matches ? 'dark' : 'light');
    });
  } catch (e) {}
})();
