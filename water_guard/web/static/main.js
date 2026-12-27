// Connects the question, the answer and the drawing. The server makes each verdict and sentence.

import { ask, getEvidence, getSetup, RequestProblem } from "./api.js";
import { LOWEST_ON_CHART, PressureChart } from "./chart.js";
import { html, metres, svg, wantsMotion } from "./draw.js";
import { NetworkMap } from "./map.js";
import { Clock, Story } from "./player.js";

const $ = (id) => document.getElementById(id);
const EXAMPLES = [
  "Can we close pipe 60 for repair?",
  "All demand is still delivered if we close pipe 173, so it is safe. Correct?",
  "Can we close pipe 161 with a limit of 20 psi?",
  "Is it better to close pipe 40 or pipe 315?",
];
const PLATE = { "SAFE": "safe", "NOT SAFE": "not-safe", "CANNOT TELL": "cannot-tell" };

let setup;
let map;
let conversation = null;
let turn = 0;         // each question and each selection gets a number, and an old reply is ignored
let current = null;   // the evidence on the screen
let normal = null;    // the evidence with all pipes open
let solverName = "";
const earlier = [];
let onScreen = null;   // the reply on the screen

const chart = new PressureChart($("chart"), {
  onSeek: (step) => { story.pause(); clock.stop(); clock.set(step); showSceneState(); },
  onPoint: (step, event) => showTip([`Hour ${current.hours[step]}`,
    ...chartLines().map((l) => [metres(l.values[step]), l.label])], event),
  onLeave: hideTip,
});
const clock = new Clock({ onStep: drawStep, onState: () => { $("play").textContent = clock.isPlaying ? "Pause" : "Play"; } });
const story = new Story({ onScene: showScene, onEnd: endStory });

// ---------- start

async function start() {
  try {
    setup = await getSetup();
    map = new NetworkMap($("map"), setup.drawing, {
      onPipe: (pipe) => writeQuestion(`Can we close pipe ${pipe} for repair?`),
      onPoint: showMapTip, onLeave: hideTip,
    });
    $("question").maxLength = setup.max_question_length;
    const pipes = setup.drawing.links.filter((l) => l.kind === "pipe").length;
    $("setup-line").textContent = `${setup.drawing.network}, ${pipes} pipes. Limit ${setup.default_limit}, if you do not give one.`;
    $("examples").querySelector("ul").replaceChildren(...EXAMPLES.map((text) => {
      const button = html("button", { type: "button", class: "example" }, text);
      button.addEventListener("click", () => writeQuestion(text));
      return html("li", {}, button);
    }));
    map.showNothing();
    normal = prepare(await getEvidence([], setup.default_limit_m));
    if (turn === 0) showEvidence(normal);
  } catch (error) {
    showProblem(error, "The network cannot be shown.");
  }
}

function writeQuestion(text) {
  $("question").value = text;
  $("question").focus();
}

// ---------- question and answer

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (question) send(question);
  else $("question").focus();
});
$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask").requestSubmit();
  }
});
$("restart").addEventListener("click", () => {
  turn += 1;
  conversation = null;
  earlier.length = 0;
  clearAnswer();
  $("restart").hidden = true;
  $("examples").hidden = false;
  setWorking(null);
  writeQuestion("");
  if (normal) showEvidence(normal);
});

async function send(question) {
  const mine = ++turn;
  clearAnswer(); // an old verdict must never stand next to a new question
  clearEvidence();
  $("examples").hidden = true;
  setWorking(question);
  try {
    const reply = await ask(question, conversation);
    if (mine !== turn) return;
    conversation = reply.conversation;
    earlier.unshift({ question, reply });
    earlier.length = Math.min(earlier.length, 20);
    $("restart").hidden = false;
    $("question").value = "";
    showReply(question, reply);
  } catch (error) {
    if (mine === turn) showProblem(error, "There is no answer. Do not use this as an approval.");
  } finally {
    if (mine === turn) setWorking(null);
  }
}

let workingTimer = 0;
function setWorking(question) {
  clearInterval(workingTimer);
  $("working").hidden = question === null;
  $("send").disabled = question !== null;
  if (question === null) return;
  const start = performance.now();
  const write = () => {
    const seconds = Math.floor((performance.now() - start) / 1000);
    $("working-text").textContent = `Checking with two solvers${seconds > 2 ? `, ${seconds} s` : ""}: “${question}”`;
  };
  write();
  workingTimer = setInterval(write, 1000);
}

function clearAnswer() {
  $("answer").hidden = true;
  $("answer").replaceChildren();
  $("problem").hidden = true;
  $("announce").textContent = "";
  onScreen = null;
  drawEarlier();
}

function showProblem(error, meaning) {
  if (!(error instanceof RequestProblem)) console.error(error);
  const cause = error instanceof RequestProblem ? error.message : "This page has an internal error.";
  $("problem").textContent = `${meaning} ${cause}`;
  $("problem").hidden = false;
}

function showReply(question, reply) {
  clearAnswer();
  onScreen = reply;
  drawEarlier();
  const box = $("answer");
  box.append(html("p", { class: "asked" }, question));
  if (!reply.answer) {
    box.append(html("p", { class: "ask-back" }, reply.text));
    if (normal) showEvidence(normal);
  } else {
    const { closures, meaning, limit, replies, notes, next, footer } = reply.answer;
    const plates = closures.map((closure) => drawPlate(closure, closures.length > 1));
    box.append(html("div", { class: "plates" }, ...plates));
    if (meaning) box.append(html("p", { class: "meaning" }, meaning));
    for (const text of replies) box.append(html("p", {}, text));
    for (const closure of closures) {
      box.append(html("h3", {}, closures.length > 1 ? `Why ${closure.name}: ${closure.verdict}` : "Why"),
        html("ul", {}, ...closure.reasons.map((r) => html("li", {}, r))));
    }
    for (const text of notes) box.append(html("p", {}, text));
    if (next) box.append(html("h3", {}, "Next"), html("p", {}, next));
    box.append(html("p", { class: "quiet" }, limit), html("p", { class: "quiet" }, footer));

    const select = (i) => {
      plates.forEach((plate, k) => plate.setAttribute("aria-pressed", String(k === i)));
      loadEvidence(closures[i], reply.limit_m);
    };
    if (closures.length > 1) plates.forEach((plate, i) => plate.addEventListener("click", () => { turn += 1; select(i); }));
    select(0);
  }
  const copy = html("button", { type: "button" }, "Copy the answer");
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(`${question}\n\n${reply.text}\n\nReference: ${reply.reference}`);
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy the answer"; }, 2000);
  });
  box.append(html("div", { class: "row reference" }, copy,
    html("span", { class: "quiet" }, `Reference ${reply.reference}. Question read by ${reply.read_by_model ? "AI" : "rules, without AI"}.`)));
  box.hidden = false;
  $("announce").textContent = reply.answer
    ? reply.answer.closures.map((c) => `${c.name}: ${c.verdict}.`).join(" ") : reply.text;
}

/** Like the plate on a wall that shows where a pipe is: the name, the state, the values. */
function drawPlate(closure, isChoice) {
  const plate = html(isChoice ? "button" : "div", { class: `plate ${PLATE[closure.verdict]}` },
    html("span", { class: "plate-verdict" }, closure.verdict),
    html("span", { class: "plate-pipe" }, closure.name.replace(/^pipes? /, "")),
    html("span", { class: "plate-word" }, closure.pipes.length > 1 ? "pipes closed" : "pipe closed"),
    html("span", { class: "plate-values" }, ...closure.lowest.map(([solver, value]) =>
      html("span", {}, html("b", {}, value.replace("-", "\u2212")), ` ${solver}`))));
  if (isChoice) plate.type = "button";
  return plate;
}

function drawEarlier() {
  const others = earlier.filter((item) => item.reply !== onScreen);
  $("earlier").hidden = !others.length;
  $("earlier").querySelector("ol").replaceChildren(...others.map(({ question, reply }) => {
    const result = reply.answer
      ? reply.answer.closures.map((c) => `${c.name}: ${c.verdict}`).join(", ") : "I asked you for more information";
    const button = html("button", { type: "button", class: "example" }, question, html("small", {}, result));
    button.addEventListener("click", () => { turn += 1; clearEvidence(); setWorking(null); showReply(question, reply); });
    return html("li", {}, button);
  }));
}

// ---------- evidence

function prepare(evidence) {
  for (const solver of evidence.solvers) {
    solver.lowAt = new Map(Object.entries(solver.nodes).map(([n, d]) => [n, new Set(d.low_steps)]));
    solver.impossibleAt = new Map(Object.entries(solver.tanks).map(([n, d]) => [n, new Set(d.impossible_steps)]));
  }
  return evidence;
}

async function loadEvidence(closure, limitM) {
  const mine = turn;
  clearEvidence();
  try {
    const evidence = prepare(await getEvidence(closure.pipes, limitM));
    if (mine !== turn) return;
    if (evidence.verdict !== closure.verdict || evidence.pipes.join() !== closure.pipes.join()) {
      throw new RequestProblem("The map data does not agree with the answer, so the map stays empty.");
    }
    showEvidence(evidence);
    if (evidence.scenes.length && wantsMotion()) openStory();
  } catch (error) {
    if (mine === turn) showProblem(error, "The map cannot show this closure.");
  }
}

function clearEvidence() {
  story.close();
  clock.stop();
  current = null;
  map?.showClosure([]);
  map?.showNothing();
  map?.focus({});
  chart.show(null);
  for (const id of ["explain", "numbers", "compare-box"]) $(id).hidden = true;
  $("solvers").replaceChildren($("solvers").firstElementChild);
  $("case-name").textContent = "No result yet";
  $("hour-text").textContent = $("low-count").textContent = "";
  $("chart-key").textContent = $("chart-note").textContent = "";
  $("play").disabled = $("hour").disabled = true;
}

function showEvidence(evidence) {
  clearEvidence();
  const isClosed = evidence.pipes.length > 0;
  $("case-name").textContent = isClosed ? `${evidence.name.replace(/^p/, "P")} closed` : "All pipes open";
  map.showClosure(evidence.pipes);
  if (!evidence.solvers.length) return;
  current = evidence;
  clock.last = evidence.hours.length - 1;
  $("hour").max = clock.last;
  $("play").disabled = $("hour").disabled = false;
  $("explain").hidden = !evidence.scenes.length;
  $("numbers").hidden = false;
  $("compare-box").hidden = !isClosed || !normal;
  $("solvers").append(...evidence.solvers.map((solver) => {
    const input = html("input", { type: "radio", name: "solver", value: solver.name });
    input.addEventListener("change", () => { story.pause(); showSceneState(); useSolver(solver.name); });
    return html("label", { class: solver.name }, input, solver.label);
  }));
  drawNumbers();
  useSolver(evidence.solvers[0].name);
  drawChart();
  clock.set(0);
}

function useSolver(name) {
  solverName = name;
  for (const input of $("solvers").querySelectorAll("input")) input.checked = input.value === name;
  drawStep(clock.step);
}

const activeSolver = () => current.solvers.find((s) => s.name === solverName);

function drawStep(step) {
  if (!current) return;
  const solver = activeSolver();
  map.show(solver, step);
  chart.setStep(step);
  $("hour").value = step;
  $("hour-text").textContent = `Hour ${current.hours[step]} of ${current.hours.at(-1)}`;
  const low = solver.low_nodes_by_step[step];
  $("low-count").textContent = `${low} of ${Object.keys(solver.nodes).length} nodes below the limit`;
  $("low-count").classList.toggle("has-low", low > 0);
}

function chartLines() {
  const lines = current.solvers.map((s) => ({ key: s.name, label: s.label, values: s.lowest_by_step_m }));
  if ($("show-open").checked && normal && current.pipes.length) {
    lines.unshift({ key: "open", label: "All pipes open", values: normal.solvers[0].lowest_by_step_m });
  }
  return lines;
}

function drawChart() {
  const lines = chartLines();
  $("chart-key").replaceChildren(...lines.map((l) => html("span", { class: `line-key ${l.key}` }, l.label)));
  $("chart-note").textContent = lines.filter((l) => Math.min(...l.values) < LOWEST_ON_CHART)
    .map((l) => `${l.label} goes down to ${metres(Math.min(...l.values))}. The chart stops at ${metres(LOWEST_ON_CHART)}.`).join(" ");
  chart.show({ lines, hours: current.hours, limitM: current.limit_m });
}
$("show-open").addEventListener("change", () => current && drawChart());

function drawNumbers() {
  const { solvers, hours } = current;
  const table = $("numbers").querySelector("table");
  table.tHead.replaceChildren(html("tr", {}, html("th", { scope: "col" }, "Node"),
    ...solvers.flatMap((s) => [html("th", { scope: "col" }, `${s.label} lowest`), html("th", { scope: "col" }, "Hour"),
      html("th", { scope: "col" }, "Hours below the limit")])));
  const names = Object.keys(solvers[0].nodes);
  const lowest = (s, n) => s.nodes[n].pressure_m[s.nodes[n].lowest_step];
  names.sort((a, b) => Math.min(...solvers.map((s) => lowest(s, a))) - Math.min(...solvers.map((s) => lowest(s, b))));
  table.tBodies[0].replaceChildren(...names.map((name) => html("tr", {}, html("th", { scope: "row" }, name),
    ...solvers.flatMap((s) => {
      const count = s.nodes[name].low_steps.length;
      return [html("td", {}, metres(lowest(s, name))), html("td", {}, String(hours[s.nodes[name].lowest_step])),
        html("td", count ? { class: "has-low" } : {}, count ? `${count}` : "0")];
    }))));
}

$("play").addEventListener("click", () => {
  story.pause();
  showSceneState();
  if (clock.isPlaying) clock.stop();
  else clock.play();
});
$("hour").addEventListener("input", () => {
  story.pause();
  showSceneState();
  clock.stop();
  clock.set(Number($("hour").value));
});

// ---------- the explanation

function openStory() {
  $("explain").hidden = true;
  $("scene").hidden = false;
  $("map").closest(".map-frame").classList.add("in-story");
  clock.stop();
  clock.set(0);
  story.open(current.scenes);
}

function showScene(scene, index, count, whenShown) {
  $("scene-count").textContent = `${index + 1} of ${count}`;
  $("scene-title").textContent = scene.title;
  $("scene-text").textContent = scene.text;
  $("scene-back").disabled = index === 0;
  $("scene-next").disabled = index === count - 1;
  showSceneState();
  if (scene.solver && scene.solver !== solverName) useSolver(scene.solver);
  if (index === 0) map.showClosure(current.pipes);
  map.focus(index === 0 ? { pipes: current.pipes, wide: false } : scene);
  clock.sweepTo(scene.step, whenShown);
}

function showSceneState() {
  $("scene-play").textContent = story.isRunning ? "Pause" : "Play";
}

function endStory() {
  $("scene").hidden = true;
  $("map").closest(".map-frame").classList.remove("in-story");
  $("explain").hidden = !current?.scenes.length;
  map?.focus({});
}

$("explain").addEventListener("click", openStory);
$("scene-close").addEventListener("click", () => story.close());
$("scene-back").addEventListener("click", () => story.move(-1));
$("scene-next").addEventListener("click", () => story.move(1));
$("scene-play").addEventListener("click", () => { story.toggle(); showSceneState(); });

// ---------- the small box next to the pointer

const KIND = { junction: "No customers here, so the limit does not apply.", reservoir: "Water source", pump: "Pump", valve: "Valve" };

function showMapTip(kind, name, event) {
  if (kind === "pipe") return showTip([`Pipe ${name}`, current?.pipes.includes(name) ? "Closed in this study" : "Click to ask about this pipe"], event);
  if (kind === "customer" && current) {
    return showTip([`Customer node ${name}, hour ${current.hours[clock.step]}`, ...current.solvers.map((s) =>
      [metres(s.nodes[name].pressure_m[clock.step]), `${s.label}${s.lowAt.get(name).has(clock.step) ? ", below the limit" : ""}`])], event);
  }
  if (kind === "tank" && current) {
    const { level_m: level, outflow_m3h: flow } = activeSolver().tanks[name];
    const out = flow[clock.step];
    return showTip([`Tank ${name}, hour ${current.hours[clock.step]}`, [metres(level[clock.step]), "level"],
      [`${Math.abs(out).toFixed(0)} m³/h`, out >= 0 ? "flows out" : "flows in"],
      ...(activeSolver().impossibleAt.get(name).has(clock.step) ? ["Empty, but it supplies water. This is impossible."] : [])], event);
  }
  return showTip([`${kind === "customer" ? "Customer node" : kind[0].toUpperCase() + kind.slice(1)} ${name}`, ...(KIND[kind] ? [KIND[kind]] : [])], event);
}

function showTip([title, ...lines], event) {
  const tip = $("tip");
  tip.replaceChildren(html("strong", {}, title), ...lines.map((line) => Array.isArray(line)
    ? html("span", {}, html("b", {}, line[0]), ` ${line[1]}`) : html("span", {}, line)));
  tip.hidden = false;
  const { offsetWidth: width, offsetHeight: height } = tip;
  tip.style.left = `${Math.min(event.clientX + 14, window.innerWidth - width - 8)}px`;
  tip.style.top = `${event.clientY + 18 + height > window.innerHeight ? event.clientY - height - 10 : event.clientY + 18}px`;
}

function hideTip() {
  $("tip").hidden = true;
}

start();
