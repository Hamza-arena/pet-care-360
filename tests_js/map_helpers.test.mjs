import assert from "node:assert/strict";
import test from "node:test";

import { installStyleImageFallback, transparentImage } from "../app/static/js/maplibre_helpers.js";


test("MapLibre style image fallback adds a transparent 1x1 placeholder once", () => {
  const listeners = {};
  const images = new Map();
  const map = {
    on: (name, callback) => { listeners[name] = callback; },
    hasImage: (id) => images.has(id),
    addImage: (id, image) => images.set(id, image),
  };

  installStyleImageFallback(map);
  listeners.styleimagemissing({ id: " " });
  listeners.styleimagemissing({ id: " " });
  listeners.styleimagemissing({ id: "" });

  assert.equal(images.size, 2);
  assert.deepEqual(images.get(" "), transparentImage());
  assert.deepEqual(images.get("petcare-transparent-placeholder"), transparentImage());
});
