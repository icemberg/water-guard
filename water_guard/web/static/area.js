// Real pipes of a real place. This view has no verdict, no pressure and no question.

import { svg } from "./draw.js";
import { MapView } from "./view.js";

export const PLACES = { tower: "Water tower", works: "Water works", pumps: "Pumping station", tank: "Water tank", valve: "Valve" };
const MANY = 500; // with more pipes than this, all pipes with the same diameter are one shape, or the map is slow

const sizeOf = (pipe) => (pipe.diameter_mm > 300 || pipe.over_mm >= 300 ? "large" : pipe.diameter_mm === null && !pipe.up_to_mm ? "unknown" : "small");

export class AreaMap extends MapView {
  constructor(element, area, { onPoint, onLeave, onView, onUserMove }) {
    super(element, area.box, { onView, onUserMove });
    const shapes = area.pipes.length > MANY
      ? [...Map.groupBy(area.pipes.keys(), (i) => `${sizeOf(area.pipes[i])} ${area.pipes[i].diameter_mm}`).values()]
        .sort((a, b) => (sizeOf(area.pipes[a[0]]) === "large") - (sizeOf(area.pipes[b[0]]) === "large")) // large pipes on top
      : area.pipes.map((_, i) => [i]);
    const pipes = svg("g", { class: "links" }, ...shapes.map((numbers) => {
      const d = numbers.map((i) => `M${area.pipes[i].points.map((p) => this.place(p).map((v) => v.toFixed(2)).join(" ")).join("L")}`).join("");
      return svg("g", { class: `real-pipe ${sizeOf(area.pipes[numbers[0]])}`, "data-kind": "real-pipe", "data-name": numbers[0] },
        svg("path", { class: "hit", d }), svg("path", { class: "edge", d }), svg("path", { class: "line", d }));
    }));
    const places = svg("g", { class: "places" }, ...area.places.map((place, i) => {
      const [x, y] = this.place([place.x, place.y]);
      const shape = place.kind === "valve" ? svg("circle", { class: "valve-dot", r: 2.6 }) : svg("rect", { x: -4, y: -4, width: 8, height: 8 });
      return svg("g", { class: "real-place", transform: `translate(${x.toFixed(1)} ${y.toFixed(1)})`,
        "data-kind": "real-place", "data-name": i },
      svg("g", { class: "mark" }, svg("circle", { class: "hit", r: place.kind === "valve" ? 5 : 10 }), shape));
    }));
    element.classList.toggle("many", area.pipes.length > MANY);
    element.replaceChildren(pipes, places);
    element.addEventListener("pointermove", (event) => {
      const mark = event.target.closest("[data-kind]");
      if (!mark) return onLeave();
      onPoint(mark.dataset.kind === "real-pipe" ? area.pipes[mark.dataset.name] : area.places[mark.dataset.name], event);
    });
    element.addEventListener("pointerleave", onLeave);
  }
}
