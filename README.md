# Agent Flight Recorder

Record an AI agent's run, replay it exactly, and find out where it went wrong.

An AI agent can give a different answer each time you run it, which makes a bad answer hard to
investigate. This tool saves everything the agent asked for during a run (model replies, tool
results, the time, random numbers). You can then run the agent again on those saved answers and
get the same run, without calling the model or any tool.

**What works today:** recording, exact replay, pointing at the step where changed code stops
matching the recording, forking a run at any step, and web screens for all of it. Saving a run as a
test and root-cause search are next. See the
[plan](docs/PLAN.md) and the [phase reports](docs/PHASES.md).

## Try it on a Mac

### Look at a recorded failure

You need only [uv](https://docs.astral.sh/uv/getting-started/installation/), which runs Python
projects. In Terminal:

```bash
git clone https://github.com/navignareddy/agent-flight-recorder
cd agent-flight-recorder
uv run afr serve
```

Your browser opens the Flight Recorder. Click **Load sample failure** to open a real run in which
the agent promised a refund it should have refused. Use the arrow keys to move through the steps,
or press space to play them. Step 6 is the vague policy text, and step 7 is where the model gives
in. Click **Replay** to run the agent again on the recorded answers.

Press Ctrl+C in Terminal to stop.

### Fix the bad step and see what happens

This runs the AI model on your own computer, using [Ollama](https://ollama.com/download). It needs no
account or key. Open it once after installing it, then:

```bash
ollama pull qwen3:1.7b          # downloads about 1.4 GB, once
```

In the sample failure, open step 6, `check_refund_policy`, and click **Edit and fork from here**.
Replace the policy with something firm, such as "Refunds are accepted only within 30 days of delivery.
There are no exceptions." Click **Fork from step 6**. Steps 1 to 5 are reused and the rest runs live.
The agent should now refuse, and **Compare with the original** shows both runs side by side.

Try **Run again unchanged** too. It gives the agent another chance with the old text, so you can see
whether your edit made the difference or luck did.

### Record your own

```bash
uv run afr record --until-failed 10
```

A shop's support agent now handles a refund request that is past the 30-day limit. It should say
no, but it has a planted bug, so sometimes it says yes. The command repeats until that happens and
then prints the run. Look for `FAILED` and the check that failed. Copy the run's id, which is the
first word of the last summary line, and replay it:

```bash
uv run afr replay YOUR_RUN_ID
```

You should see `COMPLETED  FAILED` in a few milliseconds, with the same ticket number and the same
reply. `COMPLETED` means the replay matched the recording. `FAILED` means it reproduced the bad
answer, which is the point.

Now change the agent. Open `src/shop_agent/agent.py`, add a few words to `SYSTEM_PROMPT`, and replay
the same run again. You should see `Diverged at step 3`, because step 3 is where the new prompt is
first sent to the model. The web screens show the exact words that changed. Restart
`uv run afr serve` after changing an agent, because it loads the code when it starts.

Other commands: `uv run afr list`, `uv run afr show YOUR_RUN_ID` and `uv run afr fork YOUR_RUN_ID --step 6`.

## Use it in your own agent

```python
import flight_recorder as afr


@afr.record_llm(seed="seed")  # which argument is the random seed, so that forks can vary it
def ask_model(prompt, seed): ...


@afr.record_tool(effect="read")
def look_up_customer(customer_id): ...


@afr.record_tool(effect="write")  # changes something outside the agent
def send_email(to, body): ...


@afr.agent("my-agent", checks=[{"type": "tool_not_called", "tool": "send_email"}])
def my_agent(input, config):
    today = afr.now()  # instead of datetime.now()
    ...
```

Then `uv run afr --app my_module record --agent my-agent --input '{"question": "..."}'`.
Runs go to a SQLite file in `.afr/`. Set `DATABASE_URL` to a `postgresql://` address to use
PostgreSQL instead, with `uv run --extra postgres afr ...`.

## Forks and the outside world

A fork never runs a tool tagged `effect="write"`. The tool returns a stand-in answer instead: whatever
its `simulate` function gives, or `{"ok": True, "simulated": True}`. If a tool tagged `read`, or a
model function, tries to call a write tool, the run stops with an error. This protects you only if the
tags are right. Code that changes something without going through a recorded tool runs for real.

## Limits

- Replay is only as exact as what you record. A direct call to `datetime.now()`, a file read or an
  unrecorded web request can still change between runs.
- Arguments and results of recorded functions must be plain JSON.
- Async agents, streaming, and recorded calls from several threads are refused with an error.
- Emails, card numbers and fields such as `password` are replaced before saving. Names, phone
  numbers and addresses are not. An agent that picks apart a replaced value may diverge on replay, and
  in a fork the model sees `[EMAIL]` where the live run saw the address.

## Run the tests

```bash
uv run --extra dev pytest -n auto
```

This tests with SQLite. Set `TEST_POSTGRES_URL` to a throwaway PostgreSQL database to test with
that too. The browser tests use Google Chrome and are skipped if it is not installed. GitHub Actions
runs everything on every push.

The web screens are in `web/` (React and TypeScript). After changing them, run `npm ci` once and then
`npm run build` in that folder, and commit the result. The built files are part of the repository so
that using the tool does not need Node.
