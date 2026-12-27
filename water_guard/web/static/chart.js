// The lowest customer pressure in each hour. One axis, one limit, a line for each solver.

import { metres, svg } from "./draw.js";

const HEIGHT = 190;
const SPACE = { left: 44, right: 78, top: 12, bottom: 26 };
export const LOWEST_ON_CHART = -20; // lower values are a sign of no supply, and they would flatten the chart

export class PressureChart {
  #box; #data = null; #step = 0; #onSeek; #onPoint; #onLeave; #x; #cursor;

  constructor(box, { onSeek, onPoint, onLeave }) {
    this.#box = box;
    this.#onSeek = onSeek;
    this.#onPoint = onPoint;
    this.#onLeave = onLeave;
    new ResizeObserver(() => this.#draw()).observe(box);
  }

  /** `lines`: [{ key, label, values }]. `data` null clears the chart. */
  show(data) {
    this.#data = data;
    this.#draw();
  }

  setStep(step) {
    this.#step = step;
    if (this.#cursor && this.#data) this.#cursor.setAttribute("transform", `translate(${this.#x(step)} 0)`);
  }

  #draw() {
    const width = this.#box.clientWidth;
    this.#cursor = null;
    if (!this.#data || width < 200) return this.#box.replaceChildren();
    const { lines, hours, limitM } = this.#data;
    const all = lines.flatMap((line) => line.values);
    const top = Math.max(...all, limitM) * 1.08;
    const bottom = Math.max(LOWEST_ON_CHART, Math.min(0, ...all));
    const plot = { right: width - SPACE.right, bottom: HEIGHT - SPACE.bottom };
    const x = this.#x = (i) => SPACE.left + (plot.right - SPACE.left) * (hours[i] / hours.at(-1));
    const y = (v) => SPACE.top + (plot.bottom - SPACE.top) * ((top - Math.max(v, bottom)) / (top - bottom));

    const chart = svg("svg", { width, height: HEIGHT, role: "img",
      "aria-label": `Lowest customer pressure in each hour. ${lines.map((l) =>
        `${l.label}: minimum ${metres(Math.min(...l.values))}`).join(". ")}. Limit ${metres(limitM)}.` });
    chart.append(svg("rect", { class: "below", x: SPACE.left, y: y(limitM),
      width: plot.right - SPACE.left, height: plot.bottom - y(limitM) }));
    for (const tick of ticks(bottom, top)) {
      chart.append(svg("line", { class: tick === 0 ? "grid zero" : "grid", x1: SPACE.left, x2: plot.right, y1: y(tick), y2: y(tick) }),
        svg("text", { class: "tick", x: SPACE.left - 8, y: y(tick) + 4, "text-anchor": "end" }, String(tick).replace("-", "\u2212")));
    }
    hours.forEach((hour, i) => {
      if (hour % 24 === 0) chart.append(svg("text", { class: "tick", x: x(i), y: HEIGHT - 8, "text-anchor": "middle" }, `${hour} h`));
    });
    chart.append(svg("line", { class: "limit", x1: SPACE.left, x2: plot.right, y1: y(limitM), y2: y(limitM) }),
      svg("text", { class: "limit-name", x: plot.right + 6, y: y(limitM) + 4 }, "Limit"));
    for (const line of lines) {
      chart.append(svg("polyline", { class: `series ${line.key}`,
        points: line.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ") }));
    }
    this.#cursor = svg("g", { class: "cursor" }, svg("line", { y1: SPACE.top, y2: plot.bottom }));
    const hover = svg("line", { class: "hover", y1: SPACE.top, y2: plot.bottom, visibility: "hidden" });
    const area = svg("rect", { class: "hit", x: SPACE.left, y: 0, width: plot.right - SPACE.left, height: HEIGHT });
    chart.append(this.#cursor, hover, area);

    const stepAt = (event) => {
      const part = (event.clientX - area.getBoundingClientRect().left) / (plot.right - SPACE.left);
      return Math.min(hours.length - 1, Math.max(0, Math.round(part * (hours.length - 1))));
    };
    area.addEventListener("pointermove", (event) => {
      const step = stepAt(event);
      hover.setAttribute("visibility", "visible");
      hover.setAttribute("x1", x(step));
      hover.setAttribute("x2", x(step));
      this.#onPoint(step, event);
      if (event.buttons) this.#onSeek(step);
    });
    area.addEventListener("pointerdown", (event) => this.#onSeek(stepAt(event)));
    area.addEventListener("pointerleave", () => {
      hover.setAttribute("visibility", "hidden");
      this.#onLeave();
    });
    this.#box.replaceChildren(chart);
    this.setStep(this.#step);
  }
}

function ticks(bottom, top) {
  const size = [5, 10, 20, 50, 100].find((s) => (top - bottom) / s <= 5) ?? 200;
  const found = [];
  for (let v = Math.ceil(bottom / size) * size; v <= top; v += size) found.push(v);
  return found;
}
