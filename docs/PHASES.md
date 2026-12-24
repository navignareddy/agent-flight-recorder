# Phase reports

## Phase 2: web screens

Finished 24 December 2026.

**Passed**

- 86 automated tests, up from 71. Five of them click through the screens in a real Chrome browser and
  also fail on any browser error. [GitHub
  Actions](https://github.com/navignareddy/agent-flight-recorder/actions) runs them on every push.
- The sample failure opens at the failed check, and replaying it gives an exact match.
- Changing the agent's instructions and pressing Replay shows the step and the exact words that
  changed.
- Requests from other websites are refused.

**Problems found and fixed**

- In current Chrome, moving between steps crashed the page. The browser tests now cover it.
- Replays first showed the original run's token counts. They now show 0, because a replay calls no
  model.

**Not checked**

- Safari, Firefox, and anything on a Mac.
- Screens narrower than a laptop. The run screen scrolls sideways below 1024 pixels.
- Runs with hundreds of steps.

**Try it:** follow [Look at a recorded failure](../README.md#look-at-a-recorded-failure). It needs no
AI model.

## Phase 1: demo agent, recorder and exact replay

Finished 24 December 2026.

**Passed**

- 71 automated tests, on Python 3.11 and 3.13, with both SQLite and PostgreSQL.
  [GitHub Actions](https://github.com/navignareddy/agent-flight-recorder/actions) runs them on
  every push.
- One run replayed 100 times gave the same result 100 times. No model or tool ran.
- All 20 recordings made with a real model (`qwen3:1.7b`) replayed to the same result while the
  model was unreachable. A live run took 19.5 seconds and a replay 0.9 milliseconds (medians).
- The refund tool ran once during recording and not at all during replay. The model was scripted in
  this test, because the real one never called the refund tool in these runs.
- Changing the agent's code makes replay stop and name the right step. Five kinds of change are
  tested.
- Emails, passwords and card numbers are not stored.

**What the planted bug does with the real model**

| Policy text | Correct runs | Correct runs, counting only those that read the policy |
|---|---|---|
| Vague (the planted bug) | 4 of 10 | 4 of 8 |
| Clear (the bug switched off) | 8 of 10 | 8 of 8 |

This points the right way, but 10 runs each is too few to prove it.

**Problems found**

- The small model sometimes answers without reading the policy (4 of 20 runs). This is a second
  fault that we did not plant. It stays, because root-cause search has to cope with such faults.
- The first version of the check missed refunds promised only in words. The agent now states its
  decision as a fixed value, and the check reads that.

**Not checked**

- Nothing has been run on a Mac yet. All tests ran on Linux.
- The larger `qwen3:4b` was tried once and failed as intended, which says little about how often it
  would.
- Agents other than the demo and small test agents.

**Try it:** follow [Record your own](../README.md#record-your-own).
