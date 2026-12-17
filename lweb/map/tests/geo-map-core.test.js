import { initGeoMap } from "../geo-map.js";
import test from "node:test";
import assert from "node:assert/strict";
import {
  GEO_PROVIDERS, imageryDate, projectMercator, tileUrl, unprojectMercator, visibleTiles
} from "../geo-map-core.js";

test("Web Mercator projection round trips LA coordinates", () => {
  const point = projectMercator(34.015, -118.36, 12);
  const result = unprojectMercator(point.x, point.y, 12);
  assert.ok(Math.abs(result.lat - 34.015) < 1e-8);
  assert.ok(Math.abs(result.lon + 118.36) < 1e-8);
});

test("visible tile range covers viewport and wraps x", () => {
  const tiles = visibleTiles(34, -118, 12, 900, 500);
  assert.ok(tiles.length >= 8);
  assert.ok(tiles.every(t => t.x >= 0 && t.x < 2 ** 12 && t.y >= 0 && t.y < 2 ** 12));
  assert.ok(tiles.some(t => Number.isFinite(t.left) && Number.isFinite(t.top)));
});

test("USGS imagery and NASA global satellite tile endpoints are explicit", () => {
  const usgs = GEO_PROVIDERS.usgsImagery.url(12, 654, 1582);
  assert.match(usgs, /USGSImageryOnly\/MapServer\/tile\/12\/1582\/654$/);
  const nasa = tileUrl("nasaViirs", 9, 10, 11, "2026-12-16");
  assert.match(nasa, /VIIRS_NOAA20_CorrectedReflectance_TrueColor/);
  assert.match(nasa, /2026-12-16\/GoogleMapsCompatible_Level9\/9\/11\/10\.jpeg$/);
});

test("NASA imagery date is a UTC date one day behind to avoid incomplete current-day tiles", () => {
  assert.equal(imageryDate(new Date("2026-12-17T12:00:00Z")), "2026-12-16");
});

test("geographic map browser module loads without a third-party map library", () => {
  assert.equal(typeof initGeoMap, "function");
});
