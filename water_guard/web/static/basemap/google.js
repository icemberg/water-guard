// Google Maps as a background. The page moves it, and the user does not.

import { followCamera, report } from "./frame.js";

let map = null;
const zoomFor = (worldPixels) => Math.log2(worldPixels / 256); // Google has tiles of 256 pixels
const sendLast = followCamera(({ center: [lng, lat], worldPixels }) => {
  if (!map) return;
  map.moveCamera({ center: { lat, lng }, zoom: zoomFor(worldPixels) });
  lookLater();
});

// Google calls this function if the key is wrong, or if the limit of the key is reached.
window.gm_authFailure = () => report("failed", "Google Maps refuses the key, or its limit is reached.");

// Other problems, for example billing that is not active, give only a dark map and a line in the
// console. The documents describe this line, so we read it.
const writeError = console.error;
console.error = (...parts) => {
  writeError.apply(console, parts);
  const problem = /Google Maps JavaScript API error: (\w+)/.exec(String(parts[0]));
  if (problem) report("failed", `Google Maps gives an error (${problem[1]}).`);
};

// If the service stops later, Google gives no error. It removes the pictures and writes "no imagery".
// So we look at the map some seconds after each move. We do this only if the map had pictures
// before: if Google draws in a different way one day, a good map must not count as a failure.
const LOOK_AFTER_MS = 6000;
let hadPictures = false;
let timer = 0;
const hasPictures = () => [...document.images].some((picture) =>
  picture.src.startsWith("https://") && picture.naturalWidth > 0);
function lookLater() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (hasPictures()) hadPictures = true;
    else if (hadPictures) report("failed", "Google Maps does not answer now.");
  }, LOOK_AFTER_MS);
}

window.startGoogleMap = async () => {
  try {
    const { Map } = await google.maps.importLibrary("maps");
    map = new Map(document.getElementById("map"), {
      center: { lat: 0, lng: 0 }, zoom: 3, isFractionalZoomEnabled: true, gestureHandling: "none",
      disableDefaultUI: true, clickableIcons: false, keyboardShortcuts: false,
      styles: [ // the network must stand out
        { stylers: [{ saturation: -65 }, { lightness: 25 }] },
        { featureType: "poi", elementType: "labels", stylers: [{ visibility: "off" }] },
      ],
    });
    sendLast();
    google.maps.event.addListenerOnce(map, "tilesloaded", () => {
      hadPictures = hasPictures();
      report("ready");
    });
  } catch (error) {
    console.error(error);
    report("failed", "Google Maps could not start.");
  }
};

const query = new URLSearchParams({ key: document.body.dataset.key, v: "quarterly",
  loading: "async", callback: "startGoogleMap" });
const script = document.createElement("script");
script.src = `https://maps.googleapis.com/maps/api/js?${query}`;
script.onerror = () => report("failed", "Google Maps does not answer.");
document.head.append(script);
