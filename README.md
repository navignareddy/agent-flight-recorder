# Agent Flight Recorder

Record an AI agent's run, replay it exactly, and find out where it went wrong.

An AI agent can give a different answer each time you run it, which makes a bad answer hard to
investigate. This tool saves everything the agent asked for during a run (model replies, tool
results, the time, random numbers). You can then run the agent again on those saved answers and
get the same run, without calling the model or any tool.

**What works today:** recording, exact replay, and pointing at the step where changed code stops
matching the recording. Forking a run, the web screens and root-cause search are next. See the
[plan](docs/PLAN.md) and the [phase reports](docs/PHASES.md).

## Try it on a Mac

You need [Ollama](https://ollama.com/download) (runs the AI model on your own computer) and
[uv](https://docs.astral.sh/uv/getting-started/installation/) (runs Python projects). Neither
needs an account or a key. Open Ollama once after installing it. Then, in Terminal:

```bash
ollama pull qwen3:1.7b          # downloads about 1.4 GB, once
git clone https://github.com/navignareddy/agent-flight-recorder
cd agent-flight-recorder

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
first sent to the model.

Other commands: `uv run afr list` and `uv run afr show YOUR_RUN_ID`.

## Use it in your own agent

```python
import flight_recorder as afr


@afr.record_llm
def ask_model(prompt): ...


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

## Limits

- Replay is only as exact as what you record. A direct call to `datetime.now()`, a file read or an
  unrecorded web request can still change between runs.
- Arguments and results of recorded functions must be plain JSON.
- Async agents, streaming, and recorded calls from several threads are refused with an error.
- Emails, card numbers and fields such as `password` are replaced before saving. Names, phone
  numbers and addresses are not. An agent that picks apart a replaced value may diverge on replay.

## Run the tests

```bash
uv run --extra dev pytest -n auto
```

This tests with SQLite. Set `TEST_POSTGRES_URL` to a throwaway PostgreSQL database to test with
that too. GitHub Actions runs both on every push.
