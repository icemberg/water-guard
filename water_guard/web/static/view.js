// A drawing that the engineer can move and zoom. It also gives the camera for a street map.

import { animate } from "./draw.js";

const WIDTH = 737;
const EDGE = 46;
const EARTH_RADIUS_M = 6378137;
const CLOSEST = 0.06; // the smallest part of the drawing that can fill the map
const toDegrees = (radians) => radians * 180 / Math.PI;

export class MapView {
  #svg; #origin; #unitsPerMetre; #view; #onView; #stopZoom = () => {}; #end = new AbortController();
  full;
  mark = 1; // the size of the marks, for example of a valve

  /** `box`: west, south, east, north of the drawing. */
  constructor(element, [west, south, east, north], { onView, onUserMove }) {
    this.#svg = element;
    this.#onView = onView;
    this.#origin = [west, north];
    this.#unitsPerMetre = WIDTH / (east - west);
    this.full = [0, 0, WIDTH + 2 * EDGE, (north - south) * this.#unitsPerMetre + 2 * EDGE];
    this.setView(this.full);
    this.#listenForMoves(onUserMove);
    const size = new ResizeObserver(() => this.setView(this.#view));
    size.observe(element);
    this.#end.signal.addEventListener("abort", () => size.disconnect());
  }

  /** Call this before the drawing goes away. If not, its listeners stay. */
  close() {
    this.#stopZoom();
    this.#end.abort();
  }

  place = ([x, y]) => [(x - this.#origin[0]) * this.#unitsPerMetre + EDGE,
    (this.#origin[1] - y) * this.#unitsPerMetre + EDGE];

  zoomTo(target) {
    this.#stopZoom();
    const from = this.#view;
    if (from.every((v, i) => Math.abs(v - target[i]) < 0.5)) return;
    this.#stopZoom = animate(900, (t) => this.setView(from.map((v, i) => v + (target[i] - v) * t)));
  }

  setView(view) {
    this.#view = view;
    this.#svg.setAttribute("viewBox", view.map((v) => v.toFixed(2)).join(" "));
    // Marks grow with the first steps of the zoom, and then they keep their size.
    this.mark = Math.min(1, (view[2] / this.full[2]) * 2);
    this.#svg.style.setProperty("--mark", this.mark.toFixed(3));
    if (this.#svg.clientWidth) this.#onView(this.#cameraFor(view)); // a hidden drawing has no camera
  }

  /** Give the camera again, for example to a street map that starts now. */
  sendCamera() {
    this.setView(this.#view);
  }

  showAll() {
    this.zoomTo(this.full);
  }

  /** The same view for a street map: its centre, and the size of the earth in pixels. */
  #cameraFor([x, y, width, height]) {
    const { clientWidth, clientHeight } = this.#svg;
    const pixels = Math.min(clientWidth / width, clientHeight / height) * this.#unitsPerMetre;
    const [left, top] = this.#origin;
    const east = left + (x + width / 2 - EDGE) / this.#unitsPerMetre;
    const north = top - (y + height / 2 - EDGE) / this.#unitsPerMetre;
    return {
      center: [toDegrees(east / EARTH_RADIUS_M), toDegrees(2 * Math.atan(Math.exp(north / EARTH_RADIUS_M)) - Math.PI / 2)],
      worldPixels: pixels * 2 * Math.PI * EARTH_RADIUS_M,
    };
  }

  /** Go nearer (factor below 1) or farther. The point under the pointer does not move. */
  zoomBy(factor, at = [0.5, 0.5]) {
    this.#stopZoom();
    const [x, y, width, height] = this.#view;
    const next = Math.min(this.full[2] * 1.5, Math.max(this.full[2] * CLOSEST, width * factor));
    const change = next / width;
    this.setView([x + width * at[0] * (1 - change), y + height * at[1] * (1 - change), next, height * change]);
  }

  #listenForMoves(onUserMove) {
    const element = this.#svg;
    const unit = () => { // drawing units for one pixel
      const [, , width, height] = this.#view;
      return Math.max(width / element.clientWidth, height / element.clientHeight);
    };
    let from = null;
    let wasMoved = false;
    element.addEventListener("pointerdown", (event) => {
      wasMoved = false;
      if (event.button === 0 && event.pointerType !== "touch") from = [event.clientX, event.clientY];
    });
    addEventListener("pointermove", (event) => {
      if (!from) return;
      const [dx, dy] = [event.clientX - from[0], event.clientY - from[1]];
      if (!wasMoved && Math.hypot(dx, dy) < 5) return; // a click on a pipe is not a move
      if (!wasMoved) onUserMove();
      wasMoved = true;
      this.#stopZoom();
      const [x, y, width, height] = this.#view;
      from = [event.clientX, event.clientY];
      this.setView([x - dx * unit(), y - dy * unit(), width, height]);
    }, { signal: this.#end.signal });
    addEventListener("pointerup", () => { from = null; }, { signal: this.#end.signal });
    element.addEventListener("click", (event) => { if (wasMoved) event.stopPropagation(); }, true);
    element.addEventListener("wheel", (event) => {
      if (!event.ctrlKey) return; // without Ctrl, the wheel moves the page
      event.preventDefault();
      onUserMove();
      const box = element.getBoundingClientRect();
      const [, , width, height] = this.#view;
      const at = [0.5 + (event.clientX - box.x - box.width / 2) * unit() / width,
        0.5 + (event.clientY - box.y - box.height / 2) * unit() / height];
      this.zoomBy(Math.exp(Math.sign(event.deltaY) * 0.18), at);
    }, { passive: false });
  }
}
