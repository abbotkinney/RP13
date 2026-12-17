const MAX_LAT = 85.0511287798066;
const ORIGIN = 20037508.342789244;
export const GEO_PROVIDERS = Object.freeze({
  usgsImagery: Object.freeze({
    id: "usgsImagery", label: "USGS high-resolution imagery", maxZoom: 23,
    attribution: "Map services and data available from U.S. Geological Survey, National Geospatial Program.",
    url: (z, x, y) => "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/" + z + "/" + y + "/" + x
  }),
  usgsTopo: Object.freeze({
    id: "usgsTopo", label: "USGS topographic", maxZoom: 23,
    attribution: "Map services and data available from U.S. Geological Survey, National Geospatial Program.",
    url: (z, x, y) => "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/" + z + "/" + y + "/" + x
  }),
  nasaViirs: Object.freeze({
    id: "nasaViirs", label: "NASA VIIRS satellite true color", maxZoom: 9,
    attribution: "Imagery provided by NASA Global Imagery Browse Services (GIBS), NASA/GSFC/ESDIS.",
    url: (z, x, y, date) => "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_NOAA20_CorrectedReflectance_TrueColor/default/" + date + "/GoogleMapsCompatible_Level9/" + z + "/" + y + "/" + x + ".jpeg"
  })
});
export function clampLatitude(lat) {
  return Math.max(-MAX_LAT, Math.min(MAX_LAT, Number(lat)));
}
export function projectMercator(lat, lon, zoom) {
  const scale = 256 * 2 ** zoom;
  const latitude = clampLatitude(lat) * Math.PI / 180;
  return {
    x: (Number(lon) + 180) / 360 * scale,
    y: (1 - Math.asinh(Math.tan(latitude)) / Math.PI) / 2 * scale
  };
}
export function unprojectMercator(x, y, zoom) {
  const scale = 256 * 2 ** zoom;
  const lon = x / scale * 360 - 180;
  const n = Math.PI - 2 * Math.PI * y / scale;
  const lat = 180 / Math.PI * Math.atan(Math.sinh(n));
  return { lat, lon };
}
export function visibleTiles(centerLat, centerLon, zoom, width, height) {
  const center = projectMercator(centerLat, centerLon, zoom);
  const left = center.x - width / 2;
  const top = center.y - height / 2;
  const x0 = Math.floor(left / 256);
  const y0 = Math.floor(top / 256);
  const x1 = Math.floor((left + width) / 256);
  const y1 = Math.floor((top + height) / 256);
  const count = 2 ** zoom;
  const tiles = [];
  for (let y = y0; y <= y1; y++) {
    if (y < 0 || y >= count) continue;
    for (let x = x0; x <= x1; x++) {
      const wrappedX = ((x % count) + count) % count;
      tiles.push({
        x: wrappedX, y,
        left: x * 256 - left,
        top: y * 256 - top
      });
    }
  }
  return tiles;
}
export function tileUrl(providerId, zoom, x, y, date) {
  const provider = GEO_PROVIDERS[providerId];
  if (!provider) throw new RangeError("unknown imagery provider");
  const z = Math.max(0, Math.min(provider.maxZoom, Math.floor(zoom)));
  const shift = 2 ** (Math.floor(zoom) - z);
  const tx = Math.floor(x / shift);
  const ty = Math.floor(y / shift);
  return provider.url(z, tx, ty, date);
}
export function imageryDate(now = new Date()) {
  const date = new Date(now.getTime() - 24 * 60 * 60 * 1000);
  return date.toISOString().slice(0, 10);
}
