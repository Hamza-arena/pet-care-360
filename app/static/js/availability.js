(() => {
  const button = document.getElementById("urgent-gps");
  if (button) {
    const note = document.getElementById("gps-note");
    const fail = () => {
      button.disabled = false;
      note.textContent = "Location unavailable. Enter an area or coordinates instead.";
    };
    button.hidden = false;
    button.addEventListener("click", () => {
      if (!navigator.geolocation) return fail();
      button.disabled = true;
      note.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(({ coords }) => {
        document.getElementById("lat").value = coords.latitude.toFixed(4);
        document.getElementById("lng").value = coords.longitude.toFixed(4);
        document.getElementById("area").value = "";
        document.getElementById("pin-search").click();
      }, fail, { timeout: 8000, maximumAge: 0 });
    });
    if (document.querySelector("#contacts form") && matchMedia("(max-width: 760px)").matches) {
      document.getElementById("contacts").scrollIntoView();
    }
  }

  // Measure elapsed time from the request, without trusting the visitor's clock.
  const started = Date.now() - performance.now();
  function expire(event) {
    const stale = !navigator.onLine || event?.persisted;
    const elapsed = Math.max(performance.now(), Date.now() - started) / 1000;
    document.querySelectorAll(".care-status").forEach(card => {
      const checked = Number(card.dataset.checked);
      const hours = card.querySelector("[data-hours]");
      if (hours && (stale || Math.floor(checked / 60) !== Math.floor((checked + elapsed) / 60))) {
        hours.textContent = "Regular hours · Refresh to check";
        hours.classList.remove("status-live");
        hours.removeAttribute("data-hours");
      }
      const label = card.querySelector("[data-expires]");
      if (!label || (!stale && checked + elapsed < Number(label.dataset.expires))) return;
      label.textContent = "Emergency · Unknown";
      label.classList.remove("confirmed");
      label.removeAttribute("data-expires");
      const contact = card.closest(".urgent-contact");
      if (contact) {
        const group = document.querySelector('[data-group="Unknown"]');
        group.hidden = false;
        group.append(contact);
      }
    });
    document.querySelectorAll("[data-group]").forEach(group => {
      group.hidden = !group.querySelector(".urgent-contact");
      if (group.dataset.group === "Available") document.getElementById("no-confirmed").hidden = !group.hidden;
    });
  }
  const connection = document.createElement("p");
  connection.className = "connection-note";
  connection.setAttribute("role", "status");
  connection.hidden = true;
  document.querySelector(".emergency-page, .detail-card")?.prepend(connection);
  function connectionChanged(event) {
    expire(event);
    connection.hidden = false;
    connection.textContent = navigator.onLine
      ? "Refresh to check current availability. Call before travelling."
      : "Offline · Availability cannot be confirmed. Call before travelling.";
  }
  if (!navigator.onLine) connectionChanged();
  window.addEventListener("offline", connectionChanged);
  window.addEventListener("online", connectionChanged);
  if (document.querySelector(".care-status")) {
    expire();
    window.setInterval(expire, 1000);
    window.addEventListener("pageshow", expire);
    document.addEventListener("visibilitychange", expire);
  }
})();
