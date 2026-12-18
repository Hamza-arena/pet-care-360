// Cluster the current page in screen pixels so pitch and camera zoom are respected.
export function groupPins(places, project, spacing = 46) {
  const groups = [];
  for (const place of places) {
    const point = project([place.lng, place.lat]);
    const match = groups.find(({ x, y }) => Math.hypot(point.x - x, point.y - y) < spacing);
    if (match) match.places.push(place);
    else groups.push({ x: point.x, y: point.y, places: [place] });
  }
  return groups;
}

export function setupPanel(layout, onView) {
  const panel = layout.querySelector(".find-care-panel");
  const handle = layout.querySelector("#sheet-toggle");
  const jump = layout.querySelector("#result-jump");
  const results = layout.querySelector("#results");
  const mobile = window.matchMedia("(max-width: 760px)");
  const modes = ["collapsed", "half", "full"];
  const views = layout.querySelectorAll("[data-view]");

  function setSheet(mode) {
    layout.dataset.sheet = mode;
    const closed = mode === "collapsed";
    handle.setAttribute("aria-expanded", String(!closed));
    handle.setAttribute("aria-label", closed ? "Expand panel" : "Collapse panel");
    if (closed) panel.scrollTop = 0;
  }

  function setView(list, notify = true) {
    layout.classList.toggle("list-view", list);
    views.forEach(button => button.setAttribute("aria-pressed", String(list === (button.dataset.view === "list"))));
    setSheet("half");
    if (notify) onView(list);
  }

  function reveal(element) {
    if (layout.dataset.sheet === "collapsed") setSheet("half");
    element.scrollIntoView({ block: "nearest" });
  }

  views.forEach(button => button.addEventListener("click", () => {
    setView(button.dataset.view === "list");
    if (button.dataset.view === "list" && results.querySelector(".place-card")) reveal(results.firstElementChild);
  }));
  jump.addEventListener("click", () => {
    setSheet("half");
    if (results.querySelector(".place-card")) {
      results.focus({ preventScroll: true });
      results.firstElementChild.scrollIntoView({ block: "start" });
    } else {
      panel.scrollTop = 0;
      layout.querySelector("#area-search").focus();
    }
  });

  let start = null;
  let dragged = false;
  handle.addEventListener("pointerdown", event => {
    start = event.clientY;
    dragged = false;
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener("pointercancel", () => { start = null; });
  handle.addEventListener("pointerup", event => {
    if (start == null) return;
    const delta = start - event.clientY;
    start = null;
    if (Math.abs(delta) < 22) return;
    dragged = true;
    const index = modes.indexOf(layout.dataset.sheet);
    setSheet(modes[Math.min(2, Math.max(0, index + Math.sign(delta)))]);
  });
  handle.addEventListener("click", event => {
    if (dragged && event.detail) return;
    setSheet(layout.dataset.sheet === "collapsed" ? "half" : "collapsed");
  });
  handle.addEventListener("keydown", event => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    const index = modes.indexOf(layout.dataset.sheet);
    setSheet(modes[Math.min(2, Math.max(0, index + (event.key === "ArrowUp" ? 1 : -1)))]);
  });
  mobile.addEventListener("change", () => setSheet("half"));
  return { setView, setSheet, reveal, jump, mobile, scrollToTop: () => { panel.scrollTop = 0; } };
}
