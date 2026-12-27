// Small helpers. Text always goes in as text, never as HTML.

export function svg(name, attributes = {}, ...children) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  element.append(...children);
  return element;
}

export function html(name, attributes = {}, ...children) {
  const element = document.createElement(name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  element.append(...children);
  return element;
}

export const metres = (value) => `${value.toFixed(2).replace("-", "\u2212")} m`;

const still = window.matchMedia("(prefers-reduced-motion: reduce)");
export const wantsMotion = () => !still.matches;

/** Run `frame(0..1)` for some time. Gives a function that stops it. */
export function animate(durationMs, frame, done = () => {}) {
  if (!wantsMotion() || durationMs <= 0) {
    frame(1);
    done();
    return () => {};
  }
  const start = performance.now();
  let id = requestAnimationFrame(function next(now) {
    const part = Math.min(1, Math.max(0, (now - start) / durationMs));
    frame(part < 0.5 ? 2 * part * part : 1 - 2 * (1 - part) ** 2);
    if (part < 1) id = requestAnimationFrame(next);
    else done();
  });
  return () => cancelAnimationFrame(id);
}
