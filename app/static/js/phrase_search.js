import { createRequestCoordinator } from "./find_care_state.js";

export function bindPhraseSearch(apply) {
  const panel = document.getElementById("guided-search");
  const form = document.getElementById("phrase-form");
  const preview = document.getElementById("phrase-preview");
  const status = document.getElementById("phrase-status");
  const suggested = document.getElementById("suggested-services");
  const requests = createRequestCoordinator();
  function reset() {
    requests.cancel();
    preview.hidden = true;
    status.textContent = "";
    suggested.querySelectorAll("label").forEach(label => label.remove());
    preview.reset();
  }
  form.addEventListener("input", reset);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    reset();
    const request = requests.start();
    status.textContent = "Checking the directory…";
    try {
      const response = await fetch(form.action, {
        method: "POST", body: new FormData(form), signal: request.signal,
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!request.isCurrent()) return;
      preview.elements.animal.value = data.animal;
      preview.elements.area.value = data.area;
      for (const option of document.querySelectorAll('#care-filters input[name="service"]')) {
        const label = document.createElement("label");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.name = "proposed";
        checkbox.value = option.value;
        checkbox.checked = data.services.includes(option.value);
        label.append(checkbox, option.parentElement.textContent);
        suggested.append(label);
      }
      const notes = [];
      if (data.ambiguous.length) notes.push("Multiple matches. Choose " + data.ambiguous.join(", ") + ".");
      if (data.unsupported) notes.push("Some terms were not recognised. Check the filters or use area search.");
      status.textContent = notes.join(" ") || "Review or edit your filters.";
      preview.hidden = false;
    } catch {
      if (request.isCurrent()) status.textContent = "Preview unavailable. Use the filters below.";
    } finally {
      request.finish();
    }
  });
  preview.addEventListener("submit", event => {
    event.preventDefault();
    const data = new FormData(preview);
    const services = data.getAll("proposed");
    const animal = data.get("animal");
    const area = data.get("area");
    if (services.length > 12 || !(services.length || animal || area)) {
      status.textContent = "Pick an animal, an area or up to 12 services.";
      return;
    }
    panel.open = false;
    reset();
    apply({ animal, services, area });
  });
  return () => {
    reset();
    form.reset();
    panel.open = false;
  };
}
