// Page-local delivery keys. No cookies, storage, visitor ID or search state in events.
const config = document.querySelector("script[data-metrics-url]");
if (config && !navigator.globalPrivacyControl && navigator.doNotTrack !== "1") {
  const pending = [];
  const seen = new Set();
  let flushTimer;

  async function deliver(body, retry = true) {
    try {
      const result = await fetch(config.dataset.metricsUrl, {
        method: "POST", keepalive: true, referrerPolicy: "origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": config.dataset.csrf },
        body,
      });
      if (result.status < 500) return;
    } catch {
      // A transient connection error may occur after the server commits the batch.
    }
    if (retry) setTimeout(() => deliver(body, false), 800);
  }

  function flush() {
    clearTimeout(flushTimer);
    while (pending.length) deliver(JSON.stringify(pending.splice(0, 40)));
  }

  function track(node, kind) {
    const place_id = Number(node.dataset.placeId || node.dataset.profileId);
    if (!Number.isSafeInteger(place_id) || place_id <= 0) return;
    const source = node.dataset.profileId ? "profile" :
      node.closest("#sponsored-placement") ? "sponsored" : "organic";
    if (kind === "impression" || kind === "profile") {
      const key = source + ":" + place_id;
      if (seen.has(key)) return;
      seen.add(key);
    }
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
      n => n.toString(16).padStart(2, "0")).join("");
    pending.push({ id, place_id, kind, source });
    if (kind === "impression" || kind === "profile") {
      clearTimeout(flushTimer);
      flushTimer = setTimeout(flush, 150);
    } else {
      flush();
    }
  }

  const profile = document.querySelector("[data-profile-id]");
  const selector = ".place-card[data-place-id]";
  const observer = "IntersectionObserver" in window ? new IntersectionObserver(entries => {
    for (const { target, intersectionRatio } of entries) {
      if (document.hidden || !target.isConnected || intersectionRatio < 0.5) continue;
      track(target, "impression");
      observer.unobserve(target);
    }
  }, { threshold: 0.5 }) : null;

  function observe() {
    if (document.hidden) return;
    if (profile) track(profile, "profile");
    if (observer) {
      observer.disconnect();
      document.querySelectorAll(selector).forEach(card => observer.observe(card));
    }
  }

  document.addEventListener("click", event => {
    const link = event.target.closest("a");
    const node = link?.closest(selector + ", [data-profile-id]");
    if (!node) return;
    if (node.dataset.profileId && link.classList.contains("external-booking")) return;
    if (link.protocol === "tel:") track(node, "call");
    else if (link.hostname === "wa.me") track(node, "whatsapp");
    else if (link.hostname === "www.google.com" && link.pathname === "/maps/dir/") track(node, "directions");
  }, true);
  if (observer && !profile) {
    new MutationObserver(changes => {
      if (changes.some(change => [...change.addedNodes, ...change.removedNodes].some(
        node => node.nodeType === 1 && (node.matches(selector) || node.querySelector(selector))
      ))) observe();
    }).observe(document.body, { childList: true, subtree: true });
  }
  observe();
  window.addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => document.hidden ? flush() : observe());
}
