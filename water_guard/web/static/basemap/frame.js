// The language between the main page and a map frame. Both map sources use it.
// In: { center: [longitude, latitude], worldPixels }. Out: { state: "ready" | "failed", reason }.

export function report(state, reason = "") {
  parent.postMessage({ state, reason }, location.origin);
}

/** `move` gets each camera. The last camera is kept, because the map can start later. */
export function followCamera(move) {
  let last = null;
  addEventListener("message", (event) => {
    if (event.source !== parent || event.origin !== location.origin || !event.data?.center) return;
    last = event.data;
    move(last);
  });
  return () => last && move(last);
}
