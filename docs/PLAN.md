# Agent Flight Recorder

> Record an AI agent's run, replay it exactly, change one step, and find out which step caused the failure.

**Build window:** weeks 1-2 (assumes 25-30 hours a week)
**Status:** phases 1 (demo agent, recorder, exact replay), 2 (web screens) and 3 (fork and compare) are built. See [the phase report](https://github.com/navignareddy/agent-flight-recorder/blob/main/docs/PHASES.md) for what was tested.
**Code:** <https://github.com/navignareddy/agent-flight-recorder>

## 1. The problem and the user

Priya builds a support bot. It promised a customer a refund it should not have. Running it again gives a different answer, so she cannot tell what went wrong. She needs to see the original run, test a fix, and make sure the bug never returns.

## 2. What makes it stand out

Record, replay and fork tools for agents already exist as open source (for example [rewind](https://github.com/risjai/rewind), [agentrr](https://pypi.org/project/agentrr/) and [langgraph-replay](https://pypi.org/project/langgraph-replay/)). Do not claim the idea is new. Rewind also has a `fix` command, in which a model names the failing step and suggests a repair. The angle here is **measured root-cause search**: the answer comes from rerunning edits and counting passes against an unedited control, not from a model's opinion.

1. Take a failed run.
2. Fork it at each suspicious step and change that one thing.
3. Rerun each fork several times, because model output varies.
4. Rerun the unedited run the same number of times as a control.
5. Report which change beats the control by the most, with its uncertainty, for example "editing step 5 moved passes from 1/10 to 9/10".

A second angle is **safe replay**: tools that change the world (refunds, emails) are never executed during a fork.

## 3. Scope

| Must have (week 1) | Must have (week 2) | Stretch |
|---|---|---|
| Python SDK with `@record_llm` and `@record_tool` | Fork from any step | Automatic root-cause search across all steps |
| Store runs and steps | Save a run as a test | LangGraph adapter |
| Exact replay from recordings | Manual root-cause search on a chosen step | OpenTelemetry import |
| Timeline UI | GitHub Action that runs saved tests | Shareable run links |

## 4. How it works

```mermaid
flowchart LR
  A[Your agent] --> B[Recorder SDK]
  B --> C[FastAPI server]
  C --> D[(PostgreSQL)]
  C --> E[Replay and fork engine]
  E --> F[Ollama local model]
  C <--> G[React UI]
```

- **Record:** wrap every source of randomness: model calls (`@record_llm`), tool calls (`@record_tool`), time (`flight_recorder.now()`) and random numbers (`flight_recorder.random()`).
- **Replay:** run the agent code again and answer each call from the recording. If the code asks for something different, stop and show "diverged at step N". No model or tool runs, not even a `read` tool.
- **Fork:** replay up to step N, apply the edit, then run live from there.
- **Side effects:** each tool is tagged `read` or `write`. Forks return a mock for `write` tools.
- **Where the code runs:** the recorder writes straight to the database. The API server reads from it and starts replays and forks. That way recording works without a server.

### Decisions that fill gaps in the first plan

| Question | Decision | Why |
|---|---|---|
| What counts as a failed run? | A run has a **status** (completed, error, diverged) and a separate **verdict** (passed, failed). The verdict comes from fixed checks stored with the run, such as "`issue_refund` was not called" and "`decision` is `no_refund`". A crash also fails. | "It finished" and "it did the right thing" are different facts. Fixed checks give the same answer every time; a model acting as judge would not. |
| How do we catch a refund promised only in words? | The agent ends with a structured `decision` field, and the check reads that. | In early trials the model said "I will process your refund" without calling the tool, and matching on wording missed it. |
| Temperature | 0.7, stored with each run, with a new random seed for each rerun. | At temperature 0, reruns are close to copies of each other, so a pass rate would mean little. |
| How many reruns? | 10 for each edited step and 10 for the control, then 20 more for the best edit and the control. Show a 95% interval (Wilson), not only the percentage. | 9/10 against 1/10 is clear. 6/10 against 4/10 is not, and the screen must say so. |
| How does the GitHub Action get a model? | Two jobs. **On every push:** exact replay of saved runs, which needs no model. **Nightly or by hand:** install Ollama on the runner, cache `qwen3:1.7b` (about 1.4 GB) and measure pass rates. | Free for a public repository, needs no keys, and pull requests stay fast. |
| What happens to a saved test when the agent changes on purpose? | Replay reports "needs re-recording" and names the step. It does not count as a failure of the agent. | Otherwise every prompt edit would look like a bug. |
| One planted bug or ten? | One in the demo. A separate set of 10 small scenarios, each with a known faulty step, comes with the root-cause phase to give the "x of 10" number. | The demo needs one clear story; the measurement needs several. |
| Private data | Emails, card numbers and secret fields are replaced before anything is stored. Hashes use the replaced text, so replay still matches. | Redacting later would leave a copy in the database. |
| Database column type | `JSON`, not `JSONB`. | `JSONB` reorders keys, which changes the text an agent builds from a replayed result and causes false divergence. |
| Default database | SQLite file with no setup. PostgreSQL through `DATABASE_URL`. Tests run on both. | Trying the project should take one command. |
| What can be edited in a fork? | What a step returned, or what it was asked. | Changing an answer tests "was this step's result the problem?". Changing a question tests "would it have answered better?". |
| How do repeated forks differ? | The recorder swaps in a new model seed after the fork point. `@record_llm(seed=...)` says where the seed is. | With the original seed, the model would mostly repeat itself. |
| What time is it in a fork? | The clock carries on from the original run. | Otherwise a fork made weeks later would see an order suddenly become older. |
| Not supported yet | Async agents, streaming, and recorded calls from several threads. All are refused with a clear error. | Order is what replay relies on. A silent gap would be worse than an error. |

### Data model

| Table | Key fields |
|---|---|
| `runs` | id, agent_name, code_version, mode, status, verdict, parent_run_id, input_json, config_json, checks_json, failed_checks_json, output_json, error_json, divergence_json, created_at, duration_ms. For forks, `fork_json` holds the step, the edit and the new seed. |
| `steps` | run_id, index, kind, name, effect, source (recorded, edited, live or simulated), input_json, output_json, error_json, request_hash, latency_ms, input_tokens, output_tokens |
| `tests` | id, source_run_id, assertion_json, required_pass_rate |
| `test_results` | test_id, run_id, passed, commit_sha |

### API

Built: `GET /api/runs`, `GET /api/runs/{id}`, `POST /api/runs/{id}/replay`, `POST /api/runs/{id}/fork`, `POST /api/sample`. Later: `POST /api/tests`.

The recorder writes to the database itself, so there are no routes for adding runs or steps. The screens ask again every few seconds, which is enough to follow a running agent without a WebSocket. The server has no login, so it accepts requests only from this computer and from its own pages.

## 5. Demo agent

A fake shop support agent with three tools: `lookup_order`, `check_refund_policy`, `issue_refund` (fake, tagged `write`). Plant a bug: the policy tool returns ambiguous text ("Later refunds are fine for valued customers. Use your judgement"). The customer asks for a refund on an order that is past the 30-day window, and the model often says yes. This gives your demo a story. Setting `SHOP_POLICY=clear` switches the bug off for comparison. The small model also has a second, unplanted fault: it sometimes answers without reading the policy at all. Root-cause search must not blame the policy step for those runs.

## 6. Free and open-source tools

| Job | Tool | Why it helps |
|---|---|---|
| Local model | [Ollama](https://ollama.com) with `qwen3:1.7b` (Apache 2.0 license) | No API bills or keys. Small enough for a laptop or a free GitHub runner |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic | Typed API with migrations |
| Database | PostgreSQL in Docker; [Neon](https://neon.com) free plan if hosted | JSON columns for step data |
| Frontend | React, TypeScript, Vite, Tailwind, shadcn/ui | Polished UI quickly |
| Step graph | React Flow | Shows forks as branches |
| Data fetching | TanStack Query | Caching and loading states |
| Editor and diff | Monaco Editor | Edit a step, compare outputs |
| Charts | Recharts | Pass rate and latency |
| Testing | pytest, Playwright, GitHub Actions | Unit, browser and CI tests |

## 7. UI design

**Look:** dark "flight control" theme. Green means passed, red failed, amber diverged. Always pair color with an icon and label.

**Screen 1: Runs.** Table with status, agent, duration and step count. Search and filters. A large "Load sample failure" button so a visitor can start in one click.

**Screen 2: Flight deck (main screen).**

```
+--------------------------------------------------------------+
| Run #128  FAILED            [Replay] [Fork] [Save as test]   |
+---------------+------------------------------+---------------+
| Timeline      | Step 3: check_refund_policy  | Run facts     |
| 1 User msg    | Input          Output        | tokens, time  |
| 2 Model       | [editor]       [editor]      |               |
| 3 Tool  !     |                              | Suspect score |
| 4 Model       | [Edit and fork from here]    |               |
+---------------+------------------------------+---------------+
| [<<] [<] [play] [>] [>>]  ----o---------------  step 3 of 6  |
+--------------------------------------------------------------+
```

- A scrubber like a video player; arrow keys step, space plays.
- Forks appear as branches in a graph.

**Screen 3: Compare.** Original and fork side by side, with the first difference highlighted.

**Screen 4: Root cause.** Bar chart of pass rate per edited step, with the number of reruns shown next to each bar.

**Screen 5: Tests.** Saved tests, pass history per commit.

**Friendly details:** a 60-second guided tour, helpful empty states, plain-language errors, keyboard shortcuts, works on a laptop-width screen.

## 8. Build plan

A phase is done when its tests pass in GitHub Actions and [PHASES.md](https://github.com/navignareddy/agent-flight-recorder/blob/main/docs/PHASES.md) says what passed, what failed, what was not checked, and how to try it.

| Phase | Days | Work | State |
|---|---|---|---|
| 1 | 1-5 | Demo agent, database, recorder, exact replay with divergence detection | Built |
| 2 | 6-7 | API server, runs list and timeline UI | Built |
| 3 | 8-9 | Fork and compare | Built |
| 4 | 10-11 | Save as test, GitHub Action for saved tests | Built |
| 5 | 12 | Root-cause search and screen, set of 10 planted bugs | Built |
| 6 | 13-14 | Browser tests, hosting, README, 2-minute video | Built. The [demo](https://navignareddy.github.io/agent-flight-recorder/) is public |

## 9. Testing and numbers to measure

- Replay a run 100 times; all outputs should match the recording.
- Prove no `write` tool runs during replay or fork.
- Change the agent code and confirm divergence is reported.

| Measure | Result |
|---|---|
| Replay match rate | 20 of 20 real model runs; 100 of 100 repeats of one run |
| Recording overhead per step | About 2 to 5 ms (Linux cloud machine, 4 cores) |
| Replay time compared with live run | 0.9 ms against 19.5 s (medians of 20 real runs, model on CPU) |
| Correct forks of the sample failure | 30 of 30 with the policy step fixed, 0 of 30 with no change |
| Planted bugs located by root-cause search | 10 of 10. Blaming the first step that differs: 5 of 10 |

## 10. Hosting for free

Publish the UI as a static site (GitHub Pages or Vercel's Hobby plan, which is for non-commercial use) that loads recorded sample runs from JSON files. It needs no server or GPU. Live recording and forking run locally with `uv run afr serve`.

If you want a hosted backend, Render's free web service plus Neon works, but Render sleeps after 15 idle minutes and takes about a minute to wake.

## 11. Risks

- **Small local models are erratic.** Use short tool lists and fixed-format decisions, and report pass rates, not single runs.
- **Replay is only as exact as what you capture.** State this limit in the README.
- **Private data in recordings.** Use fake data and add a simple redaction step.

## 12. Interview questions to prepare

1. Why can't you just set temperature to 0?
2. What happens when the code changes and replay diverges?
3. How do you stop a fork from sending a real refund?
4. How many reruns are enough to trust a pass rate?
5. How is this different from tracing tools and existing replay tools?

## 13. Skills and resume bullet

**Skills:** Python, FastAPI, PostgreSQL, React, TypeScript, LLM agents, evaluation, CI/CD.

> Built an agent debugger that records and replays LLM runs, forks them at any step, and locates failing steps; it found the faulty step for 10 of 10 planted bugs.
