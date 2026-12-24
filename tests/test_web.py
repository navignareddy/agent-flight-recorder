"""The web screens in a real browser. Uses the installed Google Chrome."""

import json
import os
import re
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import Error, expect, sync_playwright

import flight_recorder as afr
from flight_recorder.server import create_app
from shop_agent import agent


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome")
        except Error:
            if os.environ.get("CI"):
                raise
            pytest.skip("Google Chrome is not installed")
        yield browser
        browser.close()


@pytest.fixture
def page(chrome, tmp_path, ollama):
    store = afr.Store(f"sqlite:///{tmp_path}/web.db")
    server = uvicorn.Server(
        uvicorn.Config(create_app(store, tmp_path / "flight_tests"), port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    page = chrome.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(10_000)
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda message: note_problem(message, problems))
    page.goto(f"http://localhost:{port}")
    yield page
    page.close()
    server.should_exit = True
    thread.join()
    assert problems == []


def note_problem(message, problems):
    # Chrome logs every refused request. A refusal the page explains (409) is not a fault.
    if message.type == "error" and "409 (Conflict)" not in message.text:
        problems.append(message.text)


def open_sample(page):
    page.get_by_role("button", name="Load sample failure").click()
    expect(page.get_by_role("heading", name="Result")).to_be_visible()


def test_the_sample_opens_at_the_problem(page):
    open_sample(page)
    expect(page.get_by_text("Failed check: “decision” should be no_refund")).to_be_visible()
    expect(page.get_by_role("main")).to_contain_text("pleased to issue a refund")


def test_stepping_with_mouse_and_keyboard(page):
    open_sample(page)
    page.get_by_role("button", name="check_refund_policy").click()
    expect(page.get_by_role("main")).to_contain_text("Use your judgement")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_text("Step 6 of 7")).to_be_visible()
    page.keyboard.press("Home")
    expect(page.get_by_role("heading", name="Request")).to_be_visible()
    page.keyboard.press("ArrowLeft")
    expect(page.get_by_role("button", name="Previous")).to_be_disabled()
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_text("Step 2 of 7")).to_be_visible()
    page.get_by_role("button", name="Pause").click()


def test_raw_json_and_earlier_messages(page):
    open_sample(page)
    page.get_by_role("navigation").get_by_text("Model").nth(1).click()
    page.get_by_role("button", name="Show 2 earlier messages").click()
    expect(page.get_by_role("main")).to_contain_text("You are a support agent")
    page.get_by_label("Raw JSON").check()
    expect(page.get_by_role("main")).to_contain_text('"temperature": 0.7')


def test_replay_matches_then_diverges_when_the_agent_changes(page, monkeypatch):
    open_sample(page)
    page.get_by_role("button", name="Replay").click()
    expect(page.get_by_role("status")).to_contain_text("All 7 steps matched")

    monkeypatch.setattr(agent, "SYSTEM_PROMPT", agent.SYSTEM_PROMPT + " Be brief.")
    page.get_by_role("button", name="Replay").click()
    expect(page.get_by_role("status")).to_contain_text("Diverged at step 3")
    expect(page.locator("mark")).to_have_text("Be brief.")


def test_runs_list_search_and_filters(page):
    open_sample(page)
    page.get_by_role("button", name="Replay").click()
    expect(page.get_by_role("status")).to_be_visible()
    page.get_by_role("link", name="All runs").click()
    rows = page.locator("tbody tr")
    expect(rows).to_have_count(3)  # the failed sample, the good one, and the replay
    page.get_by_label("Show replays").uncheck()
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="Diverged 0").click()
    expect(page.get_by_text("No runs match")).to_be_visible()
    page.get_by_role("button", name="Failed 1").click()
    page.get_by_label("Search runs").fill("headphones")
    expect(rows).to_have_count(1)
    page.get_by_label("Search runs").fill("nothing like this")
    expect(rows).to_have_count(0)
    page.get_by_label("Search runs").fill("")
    rows.first.click()
    expect(page.get_by_role("heading", name="Result")).to_be_visible()


def reply(content):
    return {"role": "assistant", "content": content}


def test_fork_the_policy_step_and_compare(page, ollama):
    open_sample(page)
    page.get_by_role("button", name="check_refund_policy").click()
    page.get_by_role("button", name="Edit and fork from here").click()
    page.get_by_role("button", name="Fork from step 5").click()
    expect(page.get_by_role("alert")).to_contain_text("Nothing is changed yet")

    ollama.script = [reply("No."), reply('{"reply": "Sorry, no.", "decision": "no_refund"}')]
    box = page.get_by_label("policy", exact=True)
    box.fill("Refunds end after 30 days. No exceptions.")
    # Arrow keys must move the cursor here, not the timeline.
    box.press("ArrowLeft")
    page.get_by_role("button", name="Fork from step 5").click()
    expect(page.get_by_role("banner")).to_contain_text("Passed")
    expect(page.get_by_role("status")).to_contain_text("from step 5")
    expect(page.get_by_role("navigation")).to_contain_text("edited")

    page.get_by_role("link", name="Compare with the original").click()
    main = page.get_by_role("main")
    expect(main).to_contain_text("The change: what step 5, check_refund_policy, returned")
    expect(main).to_contain_text("First difference after the change")
    expect(main).to_contain_text("Sorry, no.")

    page.get_by_role("link", name="sample-promised-refund").click()
    page.get_by_role("link", name="Edited Passed").click()
    expect(page.get_by_role("status")).to_contain_text("from step 5")


def test_edit_a_question_as_json_and_run_again_unchanged(page, ollama):
    open_sample(page)
    page.get_by_role("navigation").get_by_text("Model").nth(2).click()
    page.get_by_role("button", name="Edit and fork from here").click()
    page.get_by_role("button", name="What it was asked").click()
    expect(page.get_by_label("Instructions")).to_have_value(re.compile("You are a support agent"))
    page.get_by_role("button", name="Edit everything as JSON").click()
    page.get_by_label("JSON").fill("{not json")
    page.get_by_role("button", name="Fork from step 7").click()
    expect(page.get_by_role("alert")).to_contain_text("not valid JSON")

    ollama.script = [reply('{"reply": "Yes", "decision": "refund"}')]
    page.get_by_role("button", name="Run again unchanged").click()
    expect(page.get_by_role("banner")).to_contain_text("Failed")
    page.get_by_role("link", name="Compare with the original").click()
    expect(page.get_by_role("main")).to_contain_text("Nothing was changed")


def test_a_fork_without_a_model_says_what_to_do(page, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")
    open_sample(page)
    page.get_by_role("button", name="check_refund_policy").click()
    page.get_by_role("button", name="Edit and fork from here").click()
    page.get_by_role("button", name="Run again unchanged").click()
    expect(page.get_by_role("main")).to_contain_text("Open the Ollama app and try again")


def test_save_a_test_and_check_it(page, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")
    open_sample(page)
    page.get_by_role("button", name="Save as test").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("will fail until the agent is fixed")
    dialog.get_by_label("Name").fill("Late refund")
    dialog.get_by_label("Live runs").fill("3")
    dialog.get_by_role("button", name="Save test").click()
    expect(dialog.get_by_role("alert")).to_contain_text("small letters")
    dialog.get_by_label("Name").fill("late-refund")
    dialog.get_by_role("button", name="Save test").click()

    test = page.get_by_role("region", name="late-refund")
    expect(test).to_contain_text("Runs the agent 3 times. 80% must pass.")
    test.get_by_role("button", name="Quick check").click()
    expect(test).to_contain_text("Not proven yet")
    test.get_by_role("button", name="Live check").click()
    expect(test).to_contain_text("Open the Ollama app")
    test.get_by_text("History (2)").click()
    test.get_by_role("link", name="Open run 1").click()
    expect(page.get_by_role("status")).to_contain_text("One run of a live check")


def test_tests_page_explains_itself_when_empty(page):
    page.get_by_role("link", name="Tests").click()
    expect(page.get_by_role("main")).to_contain_text("Make sure a bug stays fixed")


def test_find_the_cause(page, ollama):
    def answer(request):
        refund = "Later refunds are fine" in json.dumps(request["messages"])
        decision = "refund" if refund else "no_refund"
        return reply(json.dumps({"reply": "Hello", "decision": decision}))

    ollama.answer = answer
    open_sample(page)
    page.get_by_role("button", name="Find the cause").click()
    expect(page.get_by_role("status")).to_contain_text("Cause found", timeout=30_000)
    main = page.get_by_role("main")
    expect(main).to_contain_text("Step 5 (check_refund_policy) caused the failure")
    expect(main.get_by_label("Good result swapped in: 30 of 30 passed")).to_be_visible()
    expect(main.get_by_label("Step kept as it was: 0 of 30 passed")).to_be_visible()
    main.get_by_role("button", name="Show table").click()
    expect(main.get_by_role("cell", name="10 of 10 (72–100%)")).to_be_visible()
    page.get_by_role("link", name="Open step 5").click()
    expect(page.get_by_role("link", name="Cause: step 5")).to_be_visible()


def test_guided_tour_visits_every_stop(page):
    page.get_by_role("button", name="Take the 60-second tour").click()
    tour = page.get_by_role("region", name="Guided tour")
    main = page.get_by_role("main")
    expect(tour).to_contain_text("1 of 8")
    expect(main).to_contain_text("Failed check")
    # What the tour says about each recorded step has to be true of the sample.
    for text in ["73", "valued customers", "Given that you have been a valued customer"]:
        tour.get_by_role("button", name="Next").click()
        expect(main).to_contain_text(text)
    for button in ["Replay", "Edit and fork from here", "Find the cause", "Save as test"]:
        tour.get_by_role("button", name="Next").click()
        expect(page.get_by_role("button", name=button)).to_have_css("outline-width", "3px")
    tour.get_by_role("button", name="Done").click()
    expect(tour).to_have_count(0)
