// The network map. It draws marks that the server calculated, and compares no pressure.

import { svg } from "./draw.js";
import { MapView } from "./view.js";
import { Water } from "./water.js";

const TANK = { width: 26, height: 34 };
const MM_PER_UNIT = 130; // the width of a pipe on the map shows its diameter
const SHORTEST_WITH_ARROW = 30;

export class NetworkMap extends MapView {
  #links = new Map(); #customers = new Map(); #tanks = new Map(); #at = new Map(); #closed;
  water;

  constructor(element, drawing, { onPipe, onPoint, onLeave, onView, onUserMove }) {
    const xs = drawing.places.map((p) => p.x);
    const ys = drawing.places.map((p) => p.y);
    super(element, [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], { onView, onUserMove });

    const layers = ["links", "places", "closed"].map((name) => svg("g", { class: name }));
    element.replaceChildren(...layers);
    this.#closed = layers[2];
    this.water = new Water(element, this.#unitsPerRealMetre(drawing.links), () => this.mark);
    for (const link of drawing.links) layers[0].append(this.#drawLink(link, onPipe));
    // Tanks and names are last, so that no node covers them.
    const order = { junction: 0, customer: 1, reservoir: 2, tank: 3 };
    [...drawing.places].sort((a, b) => order[a.kind] - order[b.kind])
      .forEach((p) => layers[1].append(this.#drawPlace(p)));

    element.addEventListener("pointermove", (event) => {
      const mark = event.target.closest("[data-kind]");
      if (mark) onPoint(mark.dataset.kind, mark.dataset.name, event);
      else onLeave();
    });
    element.addEventListener("pointerleave", onLeave);
  }

  #drawLink(link, onPipe) {
    const points = link.points.map(this.place);
    const path = points.map((p) => p.join(",")).join(" ");
    const group = svg("g", { class: `link ${link.kind}`, "data-kind": link.kind, "data-name": link.name },
      svg("polyline", { class: "hit", points: path }), svg("polyline", { class: "edge", points: path }),
      svg("polyline", { class: "line", points: path }));
    const { at: [x, y], angle } = middle(points);
    const arrow = (d) => svg("g", { class: "way", transform: `translate(${x} ${y}) rotate(${angle})` },
      svg("g", { class: "mark" }, svg("path", { d })));
    if (link.kind === "pump") {
      group.append(svg("circle", { class: "pump-body", cx: x, cy: y, r: 7 }), arrow("M-3-4l7 4-7 4z"));
    } else {
      const stream = svg("polyline", { class: "stream", points: path });
      group.append(stream);
      this.water.add(link.name, stream);
      if (lengthOf(points) >= SHORTEST_WITH_ARROW) group.append(arrow("M-4-5 5 0-4 5-2 0z"));
    }
    if (link.diameter_mm) {
      group.style.setProperty("--wide", Math.min(7, Math.max(1.6, link.diameter_mm / MM_PER_UNIT)).toFixed(2));
    }
    if (link.kind === "pipe") group.addEventListener("click", () => onPipe(link.name));
    this.#links.set(link.name, { group, points, ends: [link.start, link.end] });
    return group;
  }

  /** Some pipes are not drawn to scale. The middle value is the scale of the map. */
  #unitsPerRealMetre(links) {
    const scales = links.filter((l) => l.length_m > 0)
      .map((l) => lengthOf(l.points.map(this.place)) / l.length_m).sort((a, b) => a - b);
    return scales[Math.floor(scales.length / 2)] ?? 0;
  }

  #drawPlace(place) {
    const [x, y] = this.place([place.x, place.y]);
    this.#at.set(place.name, [x, y]);
    const outer = svg("g", { class: `place ${place.kind}`, transform: `translate(${x} ${y})`,
      "data-kind": place.kind, "data-name": place.name });
    const group = svg("g", { class: "mark" }); // stays small when the engineer goes near
    outer.append(group);
    if (place.kind === "tank") {
      this.#drawTank(group, place);
    } else if (place.kind === "reservoir") {
      group.append(svg("path", { class: "basin", d: "M-15-8v12q0 5 5 5h20q5 0 5-5v-12" }),
        svg("path", { class: "waves", d: "M-15-3q3.75-4 7.5 0t7.5 0 7.5 0 7.5 0" }),
        svg("text", { y: -14 }, place.name));
    } else if (place.kind === "customer") {
      group.append(svg("circle", { class: "hit", r: 11 }), svg("circle", { class: "ring", r: 8 }),
        svg("circle", { class: "ok", r: 4 }), svg("path", { class: "low", d: "M0-7 7 0 0 7-7 0z" }),
        svg("text", { y: -12 }, place.name));
      this.#customers.set(place.name, outer);
    } else {
      group.append(svg("circle", { class: "hit", r: 7 }), svg("circle", { class: "dot", r: 1.8 }));
    }
    return outer;
  }

  #drawTank(group, place) {
    const { width, height } = TANK;
    const water = svg("rect", { class: "water", x: -width / 2, y: height / 2, width, height: 0 });
    group.append(
      svg("rect", { class: "hit", x: -20, y: -26, width: 40, height: 60 }),
      svg("rect", { class: "wall", x: -width / 2, y: -height / 2, width, height, rx: 2 }), water,
      svg("rect", { class: "rim", x: -width / 2, y: -height / 2, width, height, rx: 2 }),
      // These drops show the water that the solver takes from a tank with no water.
      svg("g", { class: "ghost" }, ...[0, 1, 2].map((i) =>
        svg("path", { class: `ghost-drop d${i}`, d: "M0 0q4 6 0 9q-4-3 0-9", transform: "translate(0 20)" }))),
      svg("path", { class: "cross", d: "M-9-9 9 9M9-9-9 9" }),
      svg("text", { y: -23 }, `Tank ${place.name}`),
    );
    this.#tanks.set(place.name, { group: group.parentNode, water, low: place.min_level_m, high: place.max_level_m });
  }

  /** Draw the closed valves. They close again each time that this is called. */
  showClosure(pipes) {
    for (const { group } of this.#links.values()) group.classList.remove("closed");
    this.#closed.replaceChildren(...pipes.flatMap((name) => {
      const link = this.#links.get(name);
      if (!link) return [];
      link.group.classList.add("closed");
      const { at: [x, y], angle } = middle(link.points);
      // On network drawings, a filled valve is a closed valve.
      return [svg("g", { class: "valve", transform: `translate(${x} ${y})` },
        svg("g", { class: "mark" },
          svg("g", { transform: `rotate(${angle})` }, svg("path", { class: "bow", d: "M-10-6v12L10-6v12z" })),
          svg("text", { x: 14, y: 5 }, name)))];
    }));
  }

  /** Before there is a result, no node may look good. */
  showNothing() {
    for (const [name, { group }] of this.#links) {
      group.classList.remove("flows", "back", "is-impossible");
      this.water.setSpeed(name, 0);
    }
    for (const group of this.#customers.values()) group.classList.remove("is-ok", "is-low", "focus");
    for (const { group, water } of this.#tanks.values()) {
      group.classList.remove("is-impossible", "focus");
      water.setAttribute("height", 0);
    }
  }

  show(solver, step) {
    for (const [name, { group, ends }] of this.#links) {
      const flow = solver.links[name]?.flow_m3h[step] ?? 0;
      group.classList.toggle("flows", flow !== 0);
      group.classList.toggle("back", flow < 0);
      // Water out of an empty tank is only a number of the solver. It must not look like water.
      group.classList.toggle("is-impossible", ends.some((end) => solver.impossibleAt.get(end)?.has(step)));
      this.water.setSpeed(name, Math.sign(flow) * (solver.links[name]?.speed_m_s?.[step] ?? 0));
    }
    for (const [name, group] of this.#customers) {
      const isLow = solver.lowAt.get(name).has(step);
      group.classList.toggle("is-low", isLow);
      group.classList.toggle("is-ok", !isLow);
    }
    for (const [name, tank] of this.#tanks) {
      const data = solver.tanks[name];
      const part = Math.min(1, Math.max(0, (data.level_m[step] - tank.low) / (tank.high - tank.low)));
      tank.water.setAttribute("height", TANK.height * part);
      tank.water.setAttribute("y", TANK.height * (0.5 - part));
      tank.group.classList.toggle("is-impossible", solver.impossibleAt.get(name).has(step));
    }
  }

  focus({ nodes = [], tanks = [], pipes = [], wide = true }) {
    for (const [name, group] of this.#customers) group.classList.toggle("focus", nodes.includes(name));
    for (const [name, { group }] of this.#tanks) group.classList.toggle("focus", tanks.includes(name));
    for (const name of nodes) this.#customers.get(name)?.parentNode.append(this.#customers.get(name)); // on top
    const points = [...nodes, ...tanks].map((name) => this.#at.get(name)).filter(Boolean);
    for (const name of pipes) points.push(...(this.#links.get(name)?.points ?? []));
    this.zoomTo(wide || !points.length ? this.full : this.#frame(points));
  }

  #frame(points) {
    const [, , fullWidth, fullHeight] = this.full;
    const xs = points.map((p) => p[0]);
    const ys = points.map((p) => p[1]);
    // Keep the shape of the map, and a part of the network around the place.
    const size = Math.max(0.5, (Math.max(...xs) - Math.min(...xs) + 160) / fullWidth,
      (Math.max(...ys) - Math.min(...ys) + 240) / fullHeight);
    if (size >= 0.95) return this.full;
    const width = fullWidth * size;
    const height = fullHeight * size;
    const x = (Math.max(...xs) + Math.min(...xs)) / 2 - width / 2;
    const y = (Math.max(...ys) + Math.min(...ys)) / 2 - height / 2;
    return [Math.min(Math.max(x, 0), fullWidth - width), Math.min(Math.max(y, 0), fullHeight - height), width, height];
  }
}

const lengthOf = (points) => points.slice(1)
  .reduce((sum, [x, y], i) => sum + Math.hypot(x - points[i][0], y - points[i][1]), 0);

/** The point at half of the length, and the direction there. */
function middle(points) {
  const parts = points.slice(1).map((end, i) => {
    const [x, y] = points[i];
    return { x, y, dx: end[0] - x, dy: end[1] - y, length: Math.hypot(end[0] - x, end[1] - y) };
  });
  let rest = parts.reduce((sum, p) => sum + p.length, 0) / 2;
  for (const p of parts) {
    if (rest <= p.length && p.length > 0) {
      const t = rest / p.length;
      return { at: [p.x + p.dx * t, p.y + p.dy * t], angle: Math.atan2(p.dy, p.dx) * 180 / Math.PI };
    }
    rest -= p.length;
  }
  return { at: points[0], angle: 0 };
}
