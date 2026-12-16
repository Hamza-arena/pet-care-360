export function transparentImage() {
  return { width: 1, height: 1, data: new Uint8Array([0, 0, 0, 0]) };
}

export function installStyleImageFallback(map) {
  const fallback = transparentImage();
  map.on("styleimagemissing", (event = {}) => {
    const imageId = event.id || "petcare-transparent-placeholder";
    if (!map.hasImage(imageId)) map.addImage(imageId, fallback);
  });
}
