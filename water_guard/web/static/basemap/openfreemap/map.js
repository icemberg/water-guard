// OpenFreeMap, drawn by MapLibre from our own server. The page moves it, and the user does not.

import * as maplibregl from "/basemap/openfreemap/vendor/maplibre-gl.mjs";
import { followCamera, report } from "/static/basemap/frame.js";

const MAX_ERRORS = 4; // one after the other, without a good tile between them

maplibregl.setWorkerUrl("/basemap/openfreemap/vendor/maplibre-gl-worker.mjs");
const zoomFor = (worldPixels) => Math.log2(worldPixels / 512); // MapLibre has tiles of 512 pixels

try {
  const map = new maplibregl.Map({
    container: "map", style: "https://tiles.openfreemap.org/styles/positron",
    center: [0, 0], zoom: 3, interactive: false, fadeDuration: 0,
    attributionControl: { compact: false },
  });
  const sendLast = followCamera(({ center, worldPixels }) =>
    map.jumpTo({ center, zoom: zoomFor(worldPixels) }));
  sendLast();
  let errors = 0;
  let isReady = false;
  map.on("load", () => { isReady = true; report("ready"); });
  map.on("sourcedata", (event) => { if (event.tile) errors = 0; });
  map.on("error", ({ error }) => {
    console.warn("OpenFreeMap:", error?.message);
    errors += 1;
    if (!isReady || errors >= MAX_ERRORS) report("failed", "OpenFreeMap does not answer.");
  });
  map.on("webglcontextlost", () => report("failed", "The browser stopped the map drawing."));
} catch (error) {
  console.error(error);
  report("failed", "This browser cannot draw OpenFreeMap.");
}
