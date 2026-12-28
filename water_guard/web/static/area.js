// Real pipes of a real place. This view has no verdict and no pressure. The server makes the connection check.

import { svg } from "./draw.js";
import { MapView } from "./view.js";

export const PLACES = { tower: "Water tower", works: "Water works", pumps: "Pumping station", tank: "Water tank", valve: "Valve" };
const MANY = 500; // with more pipes than this, all pipes with the same diameter are one shape, or the map is slow

const sizeOf = (pipe) => (pipe.diameter_mm > 300 || pipe.over_mm >= 300 ? "large" : pipe.diameter_mm === null && !pipe.up_to_mm ? "unknown" : "small");

export class AreaMap extends MapView {
  #area; #marks;

  constructor(element, area, { onPoint, onLeave, onView, onUserMove, onPipe }) {
    super(element, area.box, { onView, onUserMove });
    this.#area = area;
    const shapes = area.pipes.length > MANY
      ? [...Map.groupBy(area.pipes.keys(), (i) => `${sizeOf(area.pipes[i])} ${area.pipes[i].diameter_mm}`).values()]
        .sort((a, b) => (sizeOf(area.pipes[a[0]]) === "large") - (sizeOf(area.pipes[b[0]]) === "large")) // large pipes on top
      : area.pipes.map((_, i) => [i]);
    const pipes = svg("g", { class: "links" }, ...shapes.map((numbers) => {
      const d = numbers.map((i) => this.#path(i)).join("");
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
    this.#marks = svg("g", { class: "check-marks" });
    element.classList.toggle("can-check", area.example_pipe !== null);
    element.replaceChildren(pipes, this.#marks, places);
    if (area.example_pipe !== null) {
      element.addEventListener("click", (event) => {
        if (event.target.closest("[data-kind]")?.dataset.kind !== "real-pipe") return;
        const at = new DOMPoint(event.clientX, event.clientY).matrixTransform(element.getScreenCTM().inverse());
        onPipe(this.#nearest([at.x, at.y])); // many pipes are one shape, so the shape does not name the pipe
      });
    }
    element.addEventListener("pointermove", (event) => {
      const mark = event.target.closest("[data-kind]");
      if (!mark) return onLeave();
      onPoint(mark.dataset.kind === "real-pipe" ? area.pipes[mark.dataset.name] : area.places[mark.dataset.name], event);
    });
    element.addEventListener("pointerleave", onLeave);
  }

  /** Mark the closed pipe and the pipes without a link, and show all of them. */
  mark(closed, lost) {
    const line = (i, kind) => {
      const d = this.#path(i);
      return svg("g", { class: kind }, svg("path", { class: "edge", d }), svg("path", { class: "line", d }));
    };
    this.#marks.replaceChildren(...lost.map((i) => line(i, "lost-pipe")), line(closed, "closed-pipe"));
    const points = [closed, ...lost].flatMap((i) => this.#area.pipes[i].points.map(this.place));
    const [xs, ys] = [points.map((p) => p[0]), points.map((p) => p[1])];
    const [left, top, right, bottom] = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    const ratio = this.full[3] / this.full[2];
    const width = Math.max((right - left) * 1.6, (bottom - top) * 1.6 / ratio, this.full[2] * 0.15);
    this.zoomTo([(left + right - width) / 2, (top + bottom - width * ratio) / 2, width, width * ratio]);
  }

  clearMarks() {
    this.#marks.replaceChildren();
  }

  #path(i) {
    return `M${this.#area.pipes[i].points.map((p) => this.place(p).map((v) => v.toFixed(2)).join(" ")).join("L")}`;
  }

  #nearest([x, y]) {
    let best = 0;
    let least = Infinity;
    this.#area.pipes.forEach((pipe, i) => {
      const points = pipe.points.map(this.place);
      for (let k = 1; k < points.length; k += 1) {
        const [[ax, ay], [bx, by]] = [points[k - 1], points[k]];
        const [dx, dy] = [bx - ax, by - ay];
        const part = Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
        const distance = Math.hypot(x - ax - part * dx, y - ay - part * dy);
        if (distance < least) [best, least] = [i, distance];
      }
    });
    return best;
  }
}
