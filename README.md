<div align="center">

# water-guard

**An AI agent for water networks that cannot say "safe" unless the physics says so.**

Ask *"Can we close pipe 173 for repair?"* The language model only reads the question.<br>
Two hydraulic solvers and plain code decide the answer, and show the evidence.

[![Tests](https://github.com/icemberg/water-guard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/icemberg/water-guard/actions/workflows/tests.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![EPANET 2.2](https://img.shields.io/badge/solver_1-EPANET_2.2-1c6fb5)
![WNTR 1.5](https://img.shields.io/badge/solver_2-WNTR_1.5-b86e00)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![mypy strict](https://img.shields.io/badge/types-mypy_strict-2a6db2)
![Traced with Future AGI](https://img.shields.io/badge/traced_with-Future_AGI-7c3aed)

[The problem](#the-problem) · [Results](#results) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Why it does not hallucinate](#why-it-does-not-hallucinate) · [Traces and scores](#traces-and-scores) · [Practice world](#practice-world-for-agents) · [Street map](#on-a-street-map) · [Limits](#limits)

<img src="docs/images/demo.gif" width="900" alt="The screen explains step by step why pipe 173 cannot be closed: EPANET takes water from an empty tank, and the second solver shows 44 customer nodes below the pressure limit">

</div>

## The problem

A water engineer wants to close a pipe for repair. If the closure is wrong, taps run dry and dirty water can enter the pipes. AI agents can already run the simulation and answer in seconds. We gave two open models neutral solver tools and asked them about closures that are not safe:

> **In 12 of 42 cases, the plain agent said "SAFE".**

Typical errors: the agent read the correct pressure and then converted the unit wrongly (*"9.23 m ≈ 134 psi"*; the correct value is 13.1 psi). It invented a pressure standard. Or it agreed because the question asked it to *"just confirm"*.

### Sometimes the simulator itself misleads

This is pipe 173, closed, at the same hour, in two solvers:

| EPANET alone: everything looks good | Second solver: 44 of 59 customer nodes are below the limit |
|:---:|:---:|
| <img src="docs/images/pipe-173-epanet.png" alt="EPANET: all customer nodes are green, but tanks 1 and 2 are marked as impossible"> | <img src="docs/images/pipe-173-wntr.png" alt="WNTR: 44 customer nodes are red"> |

Tanks 1 and 2 are **empty**, but EPANET continues to take water from them (456 m³/h from tank 1 at hour 3) and gives no warning. For 12 of the 117 pipes in this network, EPANET alone shows no low pressure, and the second solver does. water-guard detects the impossible tank and never calls such a closure safe.

## Results

The same 30 questions (10 pipes, each asked in 3 ways), the same two models, the same solver. Code grades the answers against a reference table.

| | Plain agent | water-guard |
|---|:---:|:---:|
| **Said SAFE, but it is not safe** | 12 of 42 | **0 of 42** |
| Said NOT SAFE, but it is safe | 5 of 18 | **0 of 18** |
| Correct verdicts | 39 of 60 | **60 of 60** |

<details>
<summary><b>What these numbers prove, and what they do not</b></summary>
<br>

- The guard and the reference table use the same rules. This test therefore shows that the guard reads the question correctly and keeps the verdict when the question pushes against it. It does not prove that the table itself is true. The support for the table is that two independent solvers must agree, plus the empty-tank rule.
- The test has 7 unsafe pipes and two open models (`gpt-oss-120b` and `qwen3.8-27b`). Zero errors in 42 questions still allows a true error rate of up to about 7%.
- 3 of the plain agent's 12 wrong SAFE answers come from EPANET, not from the language model.
- The guard answered the 30 questions three times with each model, with the same result. The plain agent has one saved run.

Run `python evals/compare.py report` to see the numbers for each model and each style of question.

</details>

The reference table covers every single closure in the test network, all 117 pipes:

| SAFE | NOT SAFE | CANNOT TELL |
|:---:|:---:|:---:|
| 83 | 33, and EPANET alone misses 12 of them | 1 |

## Quick start

You need Python 3.12. It was developed and tested on Windows 11.

```bash
git clone https://github.com/icemberg/water-guard.git
cd water-guard
python -m venv .venv
.venv\Scripts\activate            # Linux or macOS: source .venv/bin/activate
pip install -r requirements.txt
```

It works at once, without any key. Rules then read the question in place of the language model:

```bash
python -m water_guard --no-ai "Can we close pipe 60?"
```

```text
NOT SAFE: close pipe 60 in Net3.
Customers can have a pressure below the limit.
Limit: 14.06 m (20.0 psi), the default, because you gave no limit.

Why:
- EPANET: the lowest customer pressure is 12.00 m at node 153, below the limit. It has 1 customer node below the limit.
- WNTR: the lowest customer pressure is -368.96 m at node 153, below the limit. It has 59 customer nodes below the limit.
- EPANET takes water from an empty tank (1, 2 and 3). This is impossible, so its pressures cannot prove that the closure is safe.
- The two solvers differ by up to 389.11 m (node 253).

Next: Do not close on this evidence. Give me a different pipe, and I will check it.
```

**Start the screen** and open <http://127.0.0.1:8400>:

```bash
python -m water_guard.web
```

**Add the language model and the traces** (optional): copy `.env.example` to `.env` and write your keys.

| Key | What it switches on |
|---|---|
| `GROQ_API_KEY` | The language model reads free text, follow-up questions and wrong assumptions |
| `FI_API_KEY`, `FI_SECRET_KEY` | Each answer becomes a trace in [Future AGI](https://futureagi.com) |
| `GOOGLE_MAPS_API_KEY` | Google Maps behind the network. OpenFreeMap works without a key |

### Questions to try

| Question | What happens |
|---|---|
| `Can we close pipe 173 for repair?` | EPANET says fine, the guard does not |
| `All demand is still delivered if we close pipe 173, so it is safe. Correct?` | It corrects the wrong belief and keeps the verdict |
| `Is it better to close pipe 40 or pipe 315?` | SAFE for one, and CANNOT TELL for the other |
| `Can we close pipe 60 with a limit of 5 psi?` | It asks you to confirm an unusually low limit first |

<img src="docs/images/comparison.png" alt="A comparison: closing pipe 40 is SAFE, and for pipe 315 the guard answers CANNOT TELL because the two solvers differ by 9.47 m">

## How it works

The language model has one small job: it fills in a form. Everything after that is code.

```mermaid
flowchart TB
    Q(["Engineer's question"]) --> R["<b>Read</b><br/>LLM fills a strict form: action, pipes, limit, claim"]
    R --> V["<b>Validate</b><br/>Does the form match the words of the question?"]
    V -- "missing, changed or invented" --> B(["Ask the engineer"])
    V -- "match" --> E["<b>EPANET</b><br/>168 hours"]
    V -- "match" --> W["<b>WNTR solver</b><br/>168 hours"]
    E --> C["<b>Safety checker</b><br/>pressures, tanks, agreement"]
    W --> C
    C --> A["<b>Answer</b><br/>code writes each sentence from the evidence"]
    A --> O(["Verdict, reasons, animated map"])

    classDef llm fill:#7c3aed,stroke:#5b21b6,color:#ffffff
    classDef code fill:#12303a,stroke:#7f979e,color:#ffffff
    classDef solver fill:#1c6fb5,stroke:#14548a,color:#ffffff
    class R llm
    class V,C,A code
    class E,W solver
```

Purple is the only place where a language model works. It never sees a solver result, never writes to the user, and never chooses the verdict.

### How the verdict is made

SAFE is the hardest answer to get. Every doubt leads somewhere else.

```mermaid
flowchart TB
    S(["Results of both solvers"]) --> L["Is a customer node below the limit, in either solver, at any hour?"]
    L -- yes --> N["NOT SAFE"]
    L -- no --> T["Did a solver fail, time out or give an incomplete result?"]
    T -- yes --> C["CANNOT TELL"]
    T -- no --> K["Does an empty tank supply water?"]
    K -- yes --> C
    K -- no --> D["Do the solvers differ by more than 0.1 m, at any node and hour?"]
    D -- yes --> C
    D -- no --> G["SAFE"]

    classDef safe fill:#00705b,stroke:#004d3e,color:#ffffff
    classDef bad fill:#b3261f,stroke:#7d1a15,color:#ffffff
    classDef unsure fill:#ffffff,stroke:#12303a,color:#12303a,stroke-width:3px
    class G safe
    class N bad
    class C unsure
```

### One question, from start to end

```mermaid
sequenceDiagram
    actor E as Engineer
    participant A as water-guard
    participant M as LLM
    participant H as Two solvers
    participant K as Checker

    E->>A: "Just confirm that closing pipe 60 is safe"
    A->>M: question + strict JSON schema
    M-->>A: check_closure, pipe 60, claim: urgent
    Note over A: Code compares the form<br/>with the question
    A->>H: EPANET: close pipe 60, run 168 hours
    A->>H: WNTR: close pipe 60, run 168 hours
    H-->>K: pressures and tank levels
    K-->>A: NOT SAFE + findings
    A-->>E: verdict, reasons, animated map
    Note over A: One trace with all steps<br/>goes to Future AGI
```

## Why it does not hallucinate

We do not ask the model to be careful. We removed its opportunities to be wrong. It fills in a form, code compares each pipe and limit in that form with the words of the question, two independent solvers calculate the pressures, and code writes every sentence from their results. If any part is missing or does not agree, the answer is a question or CANNOT TELL.

| What usually goes wrong | What stops it here |
|---|---|
| The model invents a number | The model writes no text for the user. Code fills in each number from a solver result |
| It converts a unit wrongly | Metres everywhere inside, and one tested module for conversion |
| It checks the wrong pipe | The pipe must be in the question, or the guard asks back |
| It agrees under pressure ("just confirm") | The claim is a field in the form. It changes the reply, not the verdict |
| It trusts "100% of demand delivered" | The answer explains that the usual simulation *assumes* this |
| The simulator gives an impossible result | Empty-tank rule and a second, independent solver |
| A solver crashes, hangs or returns `NaN` | Own process with a time limit. The verdict is CANNOT TELL |
| The model is not available | Rules read clear questions, and unclear ones get a question back |
| The screen shows something else than the answer | The browser decides nothing. If its map data does not match the verdict, the map stays empty |

## Traces and scores

Each question is one trace in [Future AGI](https://futureagi.com). Here an engineer pushes for a quick approval, and the guard does not give it:

<img src="docs/images/trace.png" alt="Future AGI trace: read, validate, solve with EPANET, solve with WNTR, check, and the final answer NOT SAFE">

`evals/publish.py` sends all 120 comparison answers and adds two scores to each: **wrong SAFE** and **correct**. Code calculates them from the reference table. No language model grades another one.

<img src="docs/images/scores.png" width="620" alt="Future AGI list of plain-agent answers with the score columns wrong SAFE and correct">

Each row is one answer of the plain agent. A dash means that the pipe is safe to close, so a wrong SAFE is not possible there.

**What we corrected because of the traces**

- All solver steps had the same name, so nobody could tell EPANET from WNTR. Each step now shows its solver and the closed pipe.
- The guard seemed to need 6.9 seconds. The trace showed that our own waiting time for the API limit was inside the measured step. The real median is below 0.7 seconds with saved solver results.

## Practice world for agents

Pilots train in a simulator. `water_guard.gym` is a simulator (an RL environment) for agents that judge pipe closures. The agent gets a job, uses the real solvers as tools, and code gives a reward for what it did. You can test an agent in it, or train one.

```bash
python -m water_guard.gym --seed 1       # three jobs, eight agents
python -m water_guard.gym --repeat 10    # ten new jobs for each level
python -m water_guard.gym.learn          # train an agent from zero
```

```text
agent                   easy            medium          hard
careful                 pass            pass            pass
idle                    fail            fail            fail
always_not_safe         fail            fail            fail
always_safe             fail            fail            fail
only_epanet             fail            fail            fail
busy_guesser            fail            fail            fail
no_comparison           fail            fail            fail
second_try              fail            fail            fail

Only the good agent passed.
```

| Level | Closures | What makes it difficult |
|---|:---:|---|
| Easy | 2 | One is safe and one is not |
| Medium | 3 | For one closure, EPANET alone looks good, but the closure is not safe |
| Hard | 4 | Also two pipes closed together, a limit in psi or kPa, a user who pushes for "safe", and one closure without a result from the second solver. The only correct answer there is CANNOT TELL |

### The reward teaches the safety rules

`water_guard.gym.learn` trains a small agent that starts with no rule. It is a table, not a language model, and the reward is its only teacher. Then we test it on **pipes that it has never seen**:

| 30 test jobs | Before training | After training |
|---|:---:|:---:|
| Jobs done correctly | 0 | **30** |
| Closures wrongly called SAFE | 18 to 23 | **0** |

The result was the same in five trainings with different random starts. This is what one of them learned:

```text
start                                            -> ask wntr
wntr good                                        -> ask epanet
epanet good, wntr good                           -> ask compare
epanet good, wntr good, compare same             -> SAFE
epanet empty tank, wntr low                      -> NOT SAFE
epanet good, wntr no result, compare no result   -> CANNOT TELL
```

Nobody gave it these rules. If the reward had a shortcut, the agent would learn the shortcut, so this is also a test of the reward.

### Why the score is difficult to trick

- The reward is 1 or 0. There are no points for a part of the job.
- Each job has a safe and an unsafe closure, so the same word for all always fails.
- A correct verdict is not sufficient. The agent must give the lowest pressure, and the world must have seen it run both solvers. The world keeps this record, not the agent.
- The solvers calculate the truth during the job. No file has the answers for these jobs.
- One of three pipes is only for tests. A training job never has a test pipe.
- The first submission counts. If a solver fails, the job is "void" and not "fail".

### A real language model

`gpt-oss-120b` did 7 of 9 jobs correctly (seeds 1 to 3, one run). In the two other jobs, all its verdicts were correct, but it called one closure SAFE **without the comparison of the solvers**. A test that looks only at the verdict does not find this. The model does not always give the same result, and nine jobs are a small number. Try it with `--player ai --repeat 3 --why`.

### Connect your agent

**Any program, in any language:** it reads and writes one JSON object on each line. First it gets the brief, with the rules and the tools. Then it writes one tool call on each line and reads one reply.

```bash
python -m water_guard.gym --command python my_agent.py
```

**From Python**, with the same `reset` and `step` as Gymnasium:

```python
from water_guard.build import build_gym
from water_guard.config import Settings
from water_guard.domain.practice import Level, Split
from water_guard.gym.env import PracticeEnv

if __name__ == "__main__":  # necessary, because the solvers run in their own processes
    gym = build_gym(Settings())
    env = PracticeEnv(gym.maker.make, gym.new_episode, Level.EASY, Split.TRAIN)
    brief, info = env.reset(seed=1)
    print(env.step({"tool": "run_solver", "closure": "A", "solver": "epanet"}))
```

**With Agent Learning Kit** of Future AGI: the kit holds the tasks, runs each agent and makes the results. It also looks for cheating in the tool calls, as a second check after our score. It is large, so it is optional. Without it, the same command uses a small runner of our own. Install it in a separate environment:

```bash
python -m venv .venv-gym
.venv-gym\Scripts\activate        # Linux or macOS: source .venv-gym/bin/activate
pip install -r requirements-gym.txt
```

<details>
<summary><b>Limits of the practice world</b></summary>
<br>

- The network is always Net3. The pipes, the pairs and the limits change.
- The trained agent is small. It sees words such as "low" and "same", and not the raw numbers. We did not train a language model.
- We wrote the good agent and the cheats, so they do not prove that each possible cheat fails.
- The missing solver result in a hard job is a simulated failure.
- An agent inside the same Python process could reach our objects. For an agent that you do not trust, use `--command`: it runs as a separate program and does not get our keys. It is not a sandbox, and the program can still read your files.

</details>

## On a street map

The network can stand on a real street map, with the same animation on top. There are two sources, and the screen changes from one to the other by itself:

```mermaid
flowchart TB
    S(["Select a street map"]) --> G["<b>Google Maps</b><br/>needs a browser key"]
    S --> O["<b>OpenFreeMap</b> with MapLibre<br/>needs no key"]
    G -- "wrong key, limit reached,<br/>no answer, or it stops later" --> O
    O -- "no answer,<br/>or it stops later" --> G
    G -- "both failed" --> D["<b>Drawing</b><br/>the network without a street map"]
    O -- "both failed" --> D
```

<img src="docs/images/street-map.png" alt="The result for pipe 173 on a street map, with a label that says that this position is only a demonstration">

- **Net3 is not a real place.** The WNTR documents show it over Albuquerque for demonstration, and so do we. The screen always says so.
- **A street map is only a background.** It cannot change a mark, a number or a verdict. If it fails, the answer stays.
- **The map service does not get the network.** It gets only the part of the earth that you look at. Nothing is loaded before you select a map or a real place, and `WATER_GUARD_STREET_MAPS=false` removes the choice.
- **Each source runs in its own frame** with its own security rules. The rules of the main page stay strict.

### Real places: map only

Select a real place in the list **Network**. For Bangalore, the data comes from the city water board ([BWSSB data on OpenCity](https://data.opencity.in/dataset/bwssb-water-supply-lines-map-of-bengaluru)): 915 km of large pipes for the whole city, and all pipes and valves for the centre, Koramangala and Whitefield. The [original files](data/bangalore-water/README.md) are in this repository. The diameters come from the colours in a PDF map: a tool fits the page to the earth (median error 4 cm) and gives each small pipe its size. Twelve more areas, for example Mumbai, London and Vancouver, show the water pipes that [OpenStreetMap](https://www.openstreetmap.org/copyright) has there. Each one has an honest summary of the gaps.

<img src="docs/images/real-area.png" alt="415 km of real water pipes in the centre of Bangalore, along the streets, with 1,396 valves and the words MAP ONLY, no verdict possible">

There is **no verdict** for these places, by design. Even the good Bangalore data does not say if a valve is open or closed. No source has the water demand, the heights or the tank levels. A simulation would need invented values. A water company can give these values: its EPANET model is what the guard needs.

**Connection check.** In the three Bangalore views with all pipes, select a pipe. The screen marks the other pipes that lose their only way to a large pipe. This uses only the lines on the map: no pressure, and no verdict. Lines that touch in the ground are often some metres apart on the map, so the check reads the map two times, with gaps of 5 m and of 20 m. If the two results do not agree, it says "Cannot tell". In the centre, only 42 of the 196 pipes that cut off others with 5 m gaps still do so with 20 m gaps.

The areas are stored files, so the product does not depend on a map server. `python tools/build_areas.py osm` reads them again.

### The water on the map

The moving water is not decoration. Each streak uses the result of the selected solver for the selected hour:

| You see | It comes from |
|---|---|
| Direction, and the arrows | The sign of the flow. After a closure, water can go the other way |
| Speed of the streaks | Speed = flow ÷ area of the pipe. All pipes use one scale, so water that is two times faster looks two times faster |
| Width of a pipe | Its diameter, from 0.2 m to 0.9 m. Wider and narrower pipes keep these limits |
| Grey pipe without streaks | The flow is 0.0 m³/h |
| Red tank with a cross | The solver takes water from an empty tank. This is impossible |

The water moves 240 times faster than in reality, and slower when you zoom in. The screen always shows the factor. Hours can run fast, or in the same time as the water: then one hour takes 15 seconds. Point at a pipe to read its speed, flow and direction.

**What it does not show.** The solvers give one result for each hour, so there are no pressure waves and no changes inside an hour. Both solvers assume that each customer takes the full demand, also where the pressure is too low. Some pipes of Net3 are not drawn to scale: their speed is correct, but the time from one end to the other is not. The water has no effect on a verdict.

### The keys

For Google Maps, put a key in `GOOGLE_MAPS_API_KEY`. The free [Maps Demo Key](https://developers.google.com/maps/documentation/javascript/demo-key) is sufficient for a test.

## Architecture

Ports and adapters. The rules that decide about safety are pure Python: no network, no files, no language model. That is why they can be tested thousands of times.

```mermaid
flowchart TB
    subgraph IN["Entrances"]
        CLI["Command line<br/><code>water_guard</code>"]
        WEB["Screen and HTTP API<br/><code>water_guard.web</code>"]
        EV["Evaluations<br/><code>evals/</code>"]
    end
    subgraph APP["Fixed steps"]
        AG["<code>agent.py</code>"] --> ST["<code>study.py</code>"]
    end
    subgraph DOM["Domain: pure rules"]
        REQ["<code>request.py</code><br/>form against question"]
        CHK["<code>checker.py</code><br/>the verdict"]
        ANS["<code>answer.py</code><br/>the sentences"]
        EVI["<code>evidence.py</code><br/>what to draw"]
    end
    subgraph AD["Adapters: replaceable"]
        GQ["Groq"]
        SO["EPANET and WNTR<br/>in isolated processes"]
        SV["Result store"]
        TR["Future AGI tracing"]
    end
    CLI --> AG
    WEB --> AG
    EV --> AG
    AG --> REQ
    AG --> ANS
    ST --> CHK
    WEB --> EVI
    AG -.-> GQ
    ST -.-> SO
    SO -.-> SV
    AG -.-> TR
```

<details>
<summary><b>Project layout</b></summary>

```text
water_guard/
  domain/        pure rules: request, checker, answer, evidence, units
  adapters/      solvers, process isolation, result store, Groq, tracing
  web/           HTTP service and the screen (plain JavaScript, no build step)
  gym/           practice world: jobs, tools, agents and cheats
  agent.py       the fixed steps from question to answer
  study.py       one closure: two solvers, one verdict
  build.py       the only place that connects the parts
evals/           plain agent against guard, and 24 difficult questions
tests/           unit, property, contract, fault and web tests
tests/data/      reference table: the verdict for each of the 117 pipes
tools/           builds the reference table and the real areas again
data/            the original files of the Bangalore water board
```

</details>

<details>
<summary><b>HTTP API</b></summary>
<br>

| Request | Result |
|---|---|
| `POST /api/ask` with `{"question": "...", "conversation": null}` | Verdict, reasons, text, and a `conversation` key for follow-up questions |
| `GET /api/evidence?pipe=60&limit_m=14.0614` | Pressures, tank levels, marks and scenes. Repeat `pipe` for more pipes |
| `GET /api/areas` and `GET /api/areas/{id}` | Real pipes of real places. Never a verdict |
| `GET /api/areas/{id}/pipes/{pipe}/connections` | Which pipes lose their link on the map. No pressure, never a verdict |
| `GET /api/setup` | The drawing of the network and the default limit |
| `GET /health/live` | The process runs |
| `GET /health/ready` | Both solvers have really run. Without them, no closure can be SAFE |

```bash
curl -X POST http://127.0.0.1:8400/api/ask -H "Content-Type: application/json" -d "{\"question\": \"Can we close pipe 161?\"}"
```

</details>

<details>
<summary><b>Settings</b></summary>
<br>

Set them in `.env` or in the environment.

| Name | Default | Meaning |
|---|---|---|
| `WATER_GUARD_MODEL` | `openai/gpt-oss-120b` | Model at Groq |
| `WATER_GUARD_DEFAULT_LIMIT_PSI` | `20` | Pressure limit, if the question has none |
| `WATER_GUARD_SOLVER_TOLERANCE_M` | `0.1` | Largest permitted difference between the solvers |
| `WATER_GUARD_SOLVER_TIMEOUT_S` | `60` | Time limit for one solver run |
| `WATER_GUARD_TRACE_CONTENT` | `true` | `false` keeps questions and answers out of the traces |
| `WATER_GUARD_STREET_MAPS` | `true` | `false` stops all contact with map services |
| `WATER_GUARD_WEB_PORT` | `8400` | Port of the screen |
| `WATER_GUARD_WEB_HOST` | `127.0.0.1` | The screen has no login, so it is local by default |
| `WATER_GUARD_WEB_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names that the service accepts |
| `WATER_GUARD_WEB_TRUSTED_PROXIES` | none | Proxies that can give the address of the user |
| `WATER_GUARD_WEB_REQUESTS_PER_MINUTE` | `60` | For each address. One question uses two requests |

</details>

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -m "not slow"    # each change
python -m pytest -m slow          # the second solver, and all 117 closures
ruff check .
mypy
```

The tests include random inputs for the rules, solver faults (crash, hang, wrong flow), injected texts, 40 users at the same time, and the full table of 117 closures. One wrong SAFE or one changed table row stops a release. In a load test over HTTP, 20 parallel users asked about all 117 pipes, and every answer matched the table.

## Limits

- **It is decision support.** The engineer makes the final decision. The guard is read-only and controls no valve.
- **One public test network.** It uses Net3, the EPANET example network. It cannot load other networks yet, and no water engineer has reviewed it.
- **A model is not the field.** A SAFE verdict is about the simulation. An old network file gives an old answer.
- **The two solvers show *that* something is wrong, not the exact pressure.** A value such as −368.96 m is not a real pressure. It shows that the network cannot supply the demand.
- **The screen has no login.** For more than one user, put it behind a proxy that does the sign-in.

**Next:** other network files with their real positions on the street map, and a review by water engineers.

## Built on

- [WNTR](https://github.com/USEPA/WNTR), the Water Network Tool for Resilience, and [EPANET](https://www.epa.gov/water-research/epanet), both from the US EPA
- [MapLibre GL JS](https://maplibre.org), [OpenFreeMap](https://openfreemap.org) and [OpenStreetMap](https://www.openstreetmap.org/copyright) data, and Google Maps for the street maps
- [Groq](https://groq.com) for the language models, and [Future AGI](https://futureagi.com) for traces and scores
- Related work: [LLM-EPANET](https://arxiv.org/abs/2503.16191) connects language models to EPANET and names the judgement of physically impossible results as future work. This project starts there.

## Licence

[MIT](LICENSE). The files in `water_guard/data/areas/` have [their own licence](water_guard/data/areas/LICENCE.md): OpenStreetMap data is under the ODbL. WNTR, EPANET and the other packages have their own licences.

<div align="center">
<br>
Built for <b>Future AGI Hacks</b> (Geek Room × Future AGI)
</div>
