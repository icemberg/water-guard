// The street map behind the network. There are several sources. If one fails, the next one starts.
// A street map is only a background: it never changes a mark, a number or a verdict.

import { html } from "./draw.js";

const START_LIMIT_MS = 10_000;
export const SOURCES = {
  google: { label: "Google Maps", path: "/basemap/google" },
  openfreemap: { label: "OpenFreeMap", path: "/basemap/openfreemap/" },
};

export class Basemap {
  #holder; #order; #onChange; #frame = null; #name = null; #timer = 0; #camera = null; #failed = new Map();

  /** `onChange({ name, state, failed })`: state is "off", "starting", "ready" or "none left". */
  constructor(holder, order, onChange) {
    this.#holder = holder;
    this.#order = order;
    this.#onChange = onChange;
    addEventListener("message", (event) => {
      if (event.source !== this.#frame?.contentWindow || event.origin !== location.origin) return;
      if (event.data?.state === "ready") this.#ready();
      if (event.data?.state === "failed") this.#next(event.data.reason);
    });
  }

  /** The engineer selects a source. An earlier failure does not count now. */
  use(name) {
    this.#failed.clear();
    this.#start(name);
  }

  off() {
    this.#stop();
    this.#failed.clear();
    this.#tell("off");
  }

  move(camera) {
    this.#camera = camera;
    this.#frame?.contentWindow?.postMessage(camera, location.origin);
  }

  #start(name) {
    this.#stop();
    this.#name = name;
    this.#frame = html("iframe", { title: SOURCES[name].label, src: SOURCES[name].path, tabindex: "-1" });
    this.#frame.addEventListener("load", () => this.#camera && this.move(this.#camera));
    this.#holder.append(this.#frame);
    this.#timer = setTimeout(() => this.#next(`${SOURCES[name].label} did not start in time.`), START_LIMIT_MS);
    this.#tell("starting");
  }

  #ready() {
    clearTimeout(this.#timer);
    this.#frame.classList.add("is-ready");
    this.#tell("ready");
  }

  #next(reason) {
    this.#failed.set(this.#name, reason);
    const next = this.#order.find((name) => !this.#failed.has(name));
    if (next) return this.#start(next);
    this.#stop();
    this.#tell("none left");
  }

  #stop() {
    clearTimeout(this.#timer);
    this.#frame?.remove();
    this.#frame = null;
    this.#name = null;
  }

  #tell(state) {
    this.#onChange({ name: this.#name, state, failed: [...this.#failed.values()] });
  }
}
