/* Login marketing slider: auto-advance every 60s (data-interval),
   pause on hover/focus/hidden tab, no auto-advance for reduced motion. */
(function () {
  var root = document.getElementById('loginSlider');
  if (!root) return;
  var slides = Array.prototype.slice.call(root.querySelectorAll('[data-slide]'));
  var dots = Array.prototype.slice.call(root.querySelectorAll('[data-slider-dot]'));
  var progress = root.querySelector('[data-slider-progress]');
  if (slides.length < 2) return;

  var interval = parseInt(root.getAttribute('data-interval'), 10) || 60000;
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var index = 0, timer = null, paused = false;

  function show(next) {
    index = (next + slides.length) % slides.length;
    slides.forEach(function (slide, i) {
      slide.classList.toggle('is-active', i === index);
      if (i === index) slide.removeAttribute('aria-hidden');
      else slide.setAttribute('aria-hidden', 'true');
    });
    dots.forEach(function (dot, i) {
      dot.classList.toggle('is-active', i === index);
      if (i === index) dot.setAttribute('aria-current', 'true');
      else dot.removeAttribute('aria-current');
    });
    root.setAttribute('data-active-slide', String(index));
    restartProgress();
  }

  function restartProgress() {
    if (!progress) return;
    progress.style.transition = 'none';
    progress.style.width = '0%';
    if (reduced || paused) return;
    /* Force reflow so the width transition restarts from 0. */
    void progress.offsetWidth;
    progress.style.transition = 'width ' + interval + 'ms linear';
    progress.style.width = '100%';
  }

  function stop() { if (timer) { clearInterval(timer); timer = null; } }
  function start() {
    stop();
    if (reduced || paused || document.hidden) { restartProgress(); return; }
    timer = setInterval(function () { show(index + 1); }, interval);
    restartProgress();
  }
  function setPaused(value) { paused = value; start(); }

  root.querySelector('[data-slider-prev]').addEventListener('click', function () { show(index - 1); start(); });
  root.querySelector('[data-slider-next]').addEventListener('click', function () { show(index + 1); start(); });
  dots.forEach(function (dot) {
    dot.addEventListener('click', function () {
      show(parseInt(dot.getAttribute('data-slider-dot'), 10) || 0);
      start();
    });
  });
  root.addEventListener('mouseenter', function () { setPaused(true); });
  root.addEventListener('mouseleave', function () { setPaused(false); });
  root.addEventListener('focusin', function () { setPaused(true); });
  root.addEventListener('focusout', function (e) {
    if (!root.contains(e.relatedTarget)) setPaused(false);
  });
  document.addEventListener('visibilitychange', start);

  root.setAttribute('data-active-slide', '0');
  start();
})();
