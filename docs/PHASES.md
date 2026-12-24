# Phase reports

## Phase 6: guided tour, online demo and video

Built 24 December 2026. The online demo is not public yet.

**Passed**

- A 60-second guided tour. A browser test follows it from start to end, and checks that what it says about
  the sample is true.
- The online demo works in Chrome. The tour, all 27 recorded runs, replay, compare, the root-cause report
  and the tests page opened without a browser error. Buttons that need a server say so.
- A [2-minute video](demo.mp4), silent with captions. It shows the online demo's real recordings.

**Problems found and fixed**

- The model's answer was below the conversation and often off the screen. It now comes first.

**Not done yet**

- The demo has no public address. GitHub Pages has to be switched on once by the repository's owner:
  [Settings, Pages](https://github.com/navignareddy/agent-flight-recorder/settings/pages), then set Source
  to "GitHub Actions". Then run the
  [Online demo](https://github.com/navignareddy/agent-flight-recorder/actions/workflows/demo.yml) workflow.

**Not checked**

- Safari, Firefox, phones, and anything on a Mac.
- The publishing step itself, because Pages is still off.

**Try it:** click **Take the 60-second tour** on the start page.

## Phase 5: root-cause search

Finished 24 December 2026.

**Passed**

- The search named the right step for 10 of 10 planted bugs, with the real model on
  [GitHub's machines](https://github.com/navignareddy/agent-flight-recorder/actions/runs/51516359927).
  Blaming the first step that differs from a good run would have been right for 5 of 10.

  | Planted bug | Faulty step | Passed with the good result swapped in | Passed with the step as it was |
  |---|---|---|---|
  | Vague policy | 5, policy | 10 of 10 | 0 of 10 |
  | Outdated policy | 5, policy | 10 of 10 | 0 of 10 |
  | Policy for another product | 5, policy | 10 of 10 | 0 of 10 |
  | "All sales are final" policy | 5, policy | 10 of 10 | 0 of 10 |
  | 3-day policy | 5, policy | 10 of 10 | 0 of 10 |
  | Wrong delivery date | 4, order | 10 of 10 | 1 of 10 |
  | Wrong order age | 4, order | 10 of 10 | 0 of 10 |
  | Order not found | 4, order | 10 of 10 | 0 of 10 |
  | Model makes the wrong decision | 6, model | 10 of 10 | 0 of 10 |
  | Model opens the wrong order | 3, model | 10 of 10 | 0 of 10 |

- The five policy bugs also had a harmless change in the step before. The search tried that step first
  each time and rightly passed over it.
- On the sample failure, the policy step came out as the cause: 30 of 30 runs passed with the good policy
  swapped in and 0 of 30 with the vague one. This repeats phase 3's main result with Ollama's copy of the
  model.
- 176 automated tests. They include a failure that no single step explains, where the search says so.

**Problems found and fixed**

- In the first benchmark, 4 of the 10 bugs could not be set up, because the agent's instructions were
  too weak for Ollama's copy of the model. One added field, the order's warehouse, was enough to make it
  hand out a refund. The 6 bugs that could be set up were all found. The table is from the second
  benchmark, after the fix described under phase 4.
- One test depended on luck and failed now and then. Its random numbers are now fixed.

**Not checked**

- Subtle bugs. All ten here break the agent almost every time. A step that only lowers the pass rate a
  little needs many more runs, and the search may say that it found nothing.
- Failures that need two faulty steps together.
- Longer runs, other agents and other models. I wrote both the bugs and the search, for one small agent.
- The benchmark leaves out the search's own double-check, to save time.
- Safari, Firefox, and anything on a Mac.

**Try it:** follow [Let it find the cause](../README.md#let-it-find-the-cause).

## Phase 4: save as test

Finished 24 December 2026.

**Passed**

- 176 automated tests, up from 124 after phase 3. That count includes phase 5.
  [GitHub Actions](https://github.com/navignareddy/agent-flight-recorder/actions) runs them on every
  push, and replays the saved test too.
- The live check on GitHub's machine, with the real model (`qwen3:1.7b`), tells the bug from the fix:

  | Policy text | Correct runs | Result |
  |---|---|---|
  | [Clear (the bug switched off)](https://github.com/navignareddy/agent-flight-recorder/actions/runs/51516354536) | 10 of 10 | Passed |
  | [Vague (the planted bug)](https://github.com/navignareddy/agent-flight-recorder/actions/runs/51516357107) | 0 of 10 | Failed, as it should |

**Problems found and fixed**

- **The same model name can mean different files.** Phases 1 to 3 were measured with a copy of
  `qwen3:1.7b` from Docker Hub. Ollama's own copy, which is what `ollama pull` gives you, words the
  agent's questions to the model differently. With it, the healthy agent passed only 2 of 10 runs,
  mostly because it answered without reading the policy. The agent's instructions, the order details and
  the clear policy text are now more explicit, and the samples were recorded again.
- Pressing an arrow key right after clicking a step could move from the wrong step.

**Not checked**

- Safari, Firefox, and anything on a Mac.
- The nightly run. It uses the same steps as the runs above, but has not yet passed on its own schedule.
- 10 runs cannot tell a 100% pass rate from, say, 80%. The report shows the likely range.

**Try it:** follow [Save the bug as a test](../README.md#save-the-bug-as-a-test).

## Phase 3: fork and compare

Finished 24 December 2026.

> The real-model numbers here come from Docker Hub's copy of the model and an older version of the demo
> agent. Phase 5 repeats the main one with Ollama's copy.

**Passed**

- 124 automated tests, up from 86. [GitHub
  Actions](https://github.com/navignareddy/agent-flight-recorder/actions) runs them on every push.
- Fixing the policy step repairs the sample failure. With the real model (`qwen3:1.7b`), forking the
  sample at step 6 gave:

  | Fork | Correct runs |
  |---|---|
  | Policy text made clear | 10 of 10 |
  | Nothing changed (the control) | 0 of 10 |

- Tools that change the outside world never ran in a fork. The tests fork from every step, including
  the refund step itself. The model was scripted there, because the real one never called the refund
  tool.
- Forks can be replayed exactly (28 of 28 real recordings and forks matched) and forked again.
- A database from phase 1 or 2 is upgraded without losing runs.

**Problems found and fixed**

- The first planted bug was too weak. Forks of the old sample came out right 10 of 10 times with the
  fix and 10 of 10 without it, so the fix proved nothing. The policy text now invites late refunds more
  openly, and 7 of 8 new recordings fail. The phase 1 numbers below are for the old text.
- An email address typed into an edit was saved as written. It is now replaced like everywhere else.
- If Ollama is closed or the model is missing, the message now says what to do.

**Not checked**

- Safari, Firefox, and anything on a Mac.
- Any model other than `qwen3:1.7b`, and any agent other than the demo and small test agents.
- Tools with wrong tags. A tool that changes something but is tagged `read` does run in a fork.

**Try it:** follow [Fix the bad step](../README.md#fix-the-bad-step-and-see-what-happens).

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
