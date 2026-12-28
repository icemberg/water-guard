// Moves the water in the pipes. The direction and the speed are numbers of the solver.
//
// All pipes use the same scale, so water that is two times faster also moves two times faster
// on the screen. A pipe that is not drawn to scale does not change this.

const TIMES_FASTER = 240; // 1 hour of water is 15 seconds on the screen
const PERIOD = 24;        // one streak and one gap, in drawing units. The same as in style.css.
const LONGEST_FRAME_S = 0.05;
// If a streak moves half a period in one frame, it seems to go backwards, like a wheel in a film.
const LARGEST_JUMP = 0.4;

export class Water {
  #streams = new Map(); #unitsPerMetre; #isOn = true; #isVisible = true; #frame = 0; #last = 0; #mark;

  /** `unitsPerMetre`: drawing units for one real metre. `mark`: gives the size of the marks now. */
  constructor(element, unitsPerMetre, mark) {
    this.#unitsPerMetre = unitsPerMetre;
    this.#mark = mark;
    new IntersectionObserver(([entry]) => {
      this.#isVisible = entry.isIntersecting;
      this.#run();
    }).observe(element);
  }

  /** Nearer to the pipes, the water moves slower. If not, the eye cannot follow it. */
  get timesFaster() { return TIMES_FASTER * this.#mark(); }

  add(name, line) {
    this.#streams.set(name, { line, phase: 0, metresPerSecond: 0 });
  }

  /** Positive: from the start of the pipe to its end. */
  setSpeed(name, metresPerSecond) {
    const stream = this.#streams.get(name);
    if (stream) stream.metresPerSecond = metresPerSecond;
  }

  turn(isOn) {
    this.#isOn = isOn;
    this.#run();
  }

  #run() {
    cancelAnimationFrame(this.#frame);
    if (!this.#isOn || !this.#isVisible) return;
    this.#last = performance.now();
    this.#frame = requestAnimationFrame(this.#move);
  }

  #move = (now) => {
    const seconds = Math.min(LONGEST_FRAME_S, Math.max(0, (now - this.#last) / 1000));
    this.#last = now;
    // Streaks and gaps have the size of the marks, so the size of the marks is not in the phase.
    const periodsPerMetre = this.#unitsPerMetre * TIMES_FASTER * seconds / PERIOD;
    const period = PERIOD * this.#mark();
    for (const stream of this.#streams.values()) {
      if (!stream.metresPerSecond) continue;
      const jump = stream.metresPerSecond * periodsPerMetre;
      stream.phase = (stream.phase + Math.max(-LARGEST_JUMP, Math.min(LARGEST_JUMP, jump))) % 1;
      stream.line.style.strokeDashoffset = `${(-stream.phase * period).toFixed(2)}px`;
    }
    this.#frame = requestAnimationFrame(this.#move);
  };
}
