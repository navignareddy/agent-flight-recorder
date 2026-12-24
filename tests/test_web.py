"""The web screens in a real browser. Uses the installed Google Chrome."""

import os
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
def page(chrome, tmp_path):
    store = afr.Store(f"sqlite:///{tmp_path}/web.db")
    server = uvicorn.Server(uvicorn.Config(create_app(store), port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    page = chrome.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(10_000)
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda message: message.type == "error" and problems.append(message.text))
    page.goto(f"http://localhost:{port}")
    yield page
    page.close()
    server.should_exit = True
    thread.join()
    assert problems == []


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
    expect(page.get_by_text("Step 7 of 8")).to_be_visible()
    page.keyboard.press("Home")
    expect(page.get_by_role("heading", name="Request")).to_be_visible()
    page.keyboard.press("ArrowLeft")
    expect(page.get_by_role("button", name="Previous")).to_be_disabled()
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_text("Step 2 of 8")).to_be_visible()
    page.get_by_role("button", name="Pause").click()


def test_raw_json_and_earlier_messages(page):
    open_sample(page)
    page.get_by_role("navigation").get_by_text("Model").nth(2).click()
    page.get_by_role("button", name="Show 4 earlier messages").click()
    expect(page.get_by_role("main")).to_contain_text("You are a support agent")
    page.get_by_label("Raw JSON").check()
    expect(page.get_by_role("main")).to_contain_text('"temperature": 0.7')


def test_replay_matches_then_diverges_when_the_agent_changes(page, monkeypatch):
    open_sample(page)
    page.get_by_role("button", name="Replay").click()
    expect(page.get_by_role("status")).to_contain_text("All 8 steps matched")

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
    expect(rows).to_have_count(2)
    page.get_by_label("Show replays").uncheck()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Passed 0").click()
    expect(page.get_by_text("No runs match")).to_be_visible()
    page.get_by_role("button", name="Failed 1").click()
    page.get_by_label("Search runs").fill("headphones")
    expect(rows).to_have_count(1)
    page.get_by_label("Search runs").fill("nothing like this")
    expect(rows).to_have_count(0)
    page.get_by_label("Search runs").fill("")
    rows.first.click()
    expect(page.get_by_role("heading", name="Result")).to_be_visible()
