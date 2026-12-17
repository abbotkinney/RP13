import {
  GEO_PROVIDERS, imageryDate, projectMercator, unprojectMercator, visibleTiles
} from "./geo-map-core.js";

export function initGeoMap(getSnapshot) {
  const map = document.querySelector("#geo-map");
  const tilesEl = document.querySelector("#geo-tiles");
  const markersEl = document.querySelector("#geo-markers");
  const layerSelect = document.querySelector("#geo-layer");
  const attribution = document.querySelector("#geo-attribution");
  const mapStatus = document.querySelector("#geo-status");
  if (!map || !tilesEl || !markersEl || !layerSelect) return null;

  let center = { lat: 34.015, lon: -118.36 };
  let zoom = 12;
  let providerId = layerSelect.value || "usgsImagery";
  let dragging = null;
  let failedTiles = 0;

  const escapeText = value => String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));

  function render() {
    const provider = GEO_PROVIDERS[providerId] || GEO_PROVIDERS.usgsImagery;
    zoom = Math.min(zoom, provider.maxZoom);
    const width = Math.max(1, map.clientWidth);
    const height = Math.max(1, map.clientHeight);
    const tiles = visibleTiles(center.lat, center.lon, zoom, width, height);
    failedTiles = 0;
    tilesEl.innerHTML = tiles.map(tile => {
      const url = provider.url(
        zoom, tile.x, tile.y,
        providerId === "nasaViirs" ? imageryDate() : undefined
      );
      return '<img class="geo-tile" draggable="false" alt="" src="' +
        escapeText(url) + '" style="left:' + tile.left + 'px;top:' + tile.top +
        'px" loading="lazy">';
    }).join("");
    tilesEl.querySelectorAll("img").forEach(img => {
      img.addEventListener("error", () => {
        img.style.visibility = "hidden";
        failedTiles += 1;
        if (failedTiles >= Math.min(4, tiles.length)) {
          mapStatus.textContent = "Imagery service unavailable; topology data remains local.";
        }
      }, { once: true });
    });
    markersEl.setAttribute("viewBox", "0 0 " + width + " " + height);
    markersEl.setAttribute("width", width);
    markersEl.setAttribute("height", height);
    const origin = projectMercator(center.lat, center.lon, zoom);
    const nodes = (getSnapshot()?.nodes || []).filter(n =>
      Number.isFinite(n.lat) && Number.isFinite(n.lon)
    );
    markersEl.innerHTML = nodes.map(node => {
      const point = projectMercator(node.lat, node.lon, zoom);
      const x = point.x - origin.x + width / 2;
      const y = point.y - origin.y + height / 2;
      if (x < -40 || x > width + 40 || y < -40 || y > height + 40) return "";
      return '<g class="geo-node" transform="translate(' + x.toFixed(1) + " " +
        y.toFixed(1) + ')"><circle r="7"></circle><text x="10" y="-9">' +
        escapeText(node.label || node.id) + '</text><title>' +
        escapeText(node.id) + " · " + escapeText(node.source || "unknown source") +
        '</title></g>';
    }).join("");
    attribution.textContent = provider.attribution;
    mapStatus.textContent = nodes.length
      ? nodes.length + " coordinate-bearing node record(s); markers reflect supplied coordinates only."
      : "No coordinate-bearing LWeb nodes yet. Imagery is a background layer, not network evidence.";
    document.querySelector("#geo-zoom-level").textContent = "Zoom " + zoom;
  }

  function setProvider(id) {
    if (!GEO_PROVIDERS[id]) return;
    providerId = id;
    zoom = Math.min(zoom, GEO_PROVIDERS[id].maxZoom);
    render();
  }

  function setZoom(next) {
    const max = GEO_PROVIDERS[providerId].maxZoom;
    zoom = Math.max(2, Math.min(max, next));
    render();
  }

  layerSelect.addEventListener("change", () => setProvider(layerSelect.value));
  document.querySelector("#geo-zoom-in")?.addEventListener("click", () => setZoom(zoom + 1));
  document.querySelector("#geo-zoom-out")?.addEventListener("click", () => setZoom(zoom - 1));
  map.addEventListener("wheel", event => {
    event.preventDefault();
    setZoom(zoom + (event.deltaY < 0 ? 1 : -1));
  }, { passive: false });
  map.addEventListener("pointerdown", event => {
    dragging = { x: event.clientX, y: event.clientY };
    map.setPointerCapture(event.pointerId);
  });
  map.addEventListener("pointermove", event => {
    if (!dragging) return;
    const dx = event.clientX - dragging.x;
    const dy = event.clientY - dragging.y;
    dragging = { x: event.clientX, y: event.clientY };
    const point = projectMercator(center.lat, center.lon, zoom);
    center = unprojectMercator(point.x - dx, point.y - dy, zoom);
    render();
  });
  const endDrag = () => { dragging = null; };
  map.addEventListener("pointerup", endDrag);
  map.addEventListener("pointercancel", endDrag);
  window.addEventListener("resize", render);
  window.addEventListener("lweb-topology-updated", render);
  render();
  return Object.freeze({
    render,
    setProvider,
    setCenter: (lat, lon) => { center = { lat, lon }; render(); },
    setZoom,
    state: () => Object.freeze({ ...center, zoom, providerId })
  });
}
