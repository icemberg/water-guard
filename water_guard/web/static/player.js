// The clock of the map, and the explanation in scenes.

import { animate, wantsMotion } from "./draw.js";

const HOURS_PER_SECOND = 9;
const SWEEP_MS = 1400;

/** Moves through the hours. `onStep` draws one hour. */
export class Clock {
  #timer = 0; #stopSweep = () => {}; #onStep; #onState;
  step = 0;
  last = 0;

  constructor({ onStep, onState }) {
    this.#onStep = onStep;
    this.#onState = onState;
  }

  get isPlaying() { return this.#timer !== 0; }

  set(step) {
    this.step = Math.min(this.last, Math.max(0, step));
    this.#onStep(this.step);
  }

  play() {
    this.stop();
    if (this.step >= this.last) this.set(0);
    this.#timer = setInterval(() => {
      if (this.step >= this.last) this.stop();
      else this.set(this.step + 1);
    }, 1000 / HOURS_PER_SECOND);
    this.#onState();
  }

  stop() {
    clearInterval(this.#timer);
    this.#timer = 0;
    this.#stopSweep();
    this.#onState();
  }

  /** Run through the hours between here and there, so that the change is visible. */
  sweepTo(step, done) {
    this.stop();
    const from = this.step;
    if (from === step) return done();
    this.#stopSweep = animate(SWEEP_MS, (t) => this.set(Math.round(from + (step - from) * t)), done);
  }
}

/** Shows the scenes in order. The engineer can stop, go back and continue. */
export class Story {
  #scenes = []; #index = 0; #timer = 0; #isRunning = false; #show; #onEnd;

  constructor({ onScene, onEnd }) {
    this.#show = onScene;
    this.#onEnd = onEnd;
  }

  get isRunning() { return this.#isRunning; }
  get isLast() { return this.#index === this.#scenes.length - 1; }

  open(scenes) {
    this.#scenes = scenes;
    this.#isRunning = wantsMotion(); // with reduced motion, the engineer selects each scene
    this.#go(0);
  }

  close() {
    this.pause();
    this.#scenes = [];
    this.#onEnd();
  }

  pause() {
    clearTimeout(this.#timer);
    this.#isRunning = false;
  }

  toggle() {
    if (this.#isRunning) {
      this.pause();
      this.#go(this.#index);
      return;
    }
    this.#isRunning = true;
    this.#go(this.isLast ? 0 : this.#index + 1);
  }

  move(by) {
    this.pause();
    this.#go(Math.min(this.#scenes.length - 1, Math.max(0, this.#index + by)));
  }

  #go(index) {
    clearTimeout(this.#timer);
    this.#index = index;
    const scene = this.#scenes[index];
    if (this.isLast) this.#isRunning = false;
    this.#show(scene, index, this.#scenes.length, () => {
      // Time to read: about 14 characters each second, and never less than 4 seconds.
      if (this.#isRunning) this.#timer = setTimeout(() => this.#go(index + 1), Math.max(4000, scene.text.length * 70));
    });
  }
}
