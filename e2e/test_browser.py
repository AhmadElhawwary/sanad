"""The same user flow in a real Chromium browser (run in CI).

    python -m playwright install --with-deps chromium
    BASE_URL=http://127.0.0.1:8000 pytest e2e/test_browser.py
"""
import os
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000")


@pytest.fixture
def page():
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(BASE + "/")
        yield pg
        browser.close()
        assert not errors, errors


def ask(page, question):
    page.fill("#question", question)
    with page.expect_response("**/api/ask"):
        page.click("#ask-btn")
    page.wait_for_function("document.querySelector('#ask-btn').textContent === 'Ask'")


def test_arabic_answer_with_highlighted_source(page):
    page.wait_for_selector("#doc-list li[data-doc-id]")
    ask(page, "كم يوما مدة الاجازة السنويه؟")
    assert "21" in page.text_content("#answer-text")
    quote = page.text_content("#citations blockquote")
    page.click("#citations .cite")
    page.wait_for_selector("#source[open] mark#cited")
    assert page.text_content("#cited") == quote
    assert page.is_visible("#cited")


def test_refusal_and_right_to_left_layout(page):
    ask(page, "What is the warranty on the Orbit X3 router?")
    assert page.get_attribute("#answer-text", "data-answerable") == "false"
    assert page.locator("#citations li").count() == 0
    ask(page, "كم مرة يمكن تجديد الاستعارة؟")
    direction = page.eval_on_selector("#answer-text", "el => getComputedStyle(el).direction")
    assert direction == "rtl"


def test_upload_ask_and_remove(page, tmp_path):
    name = f"Kestrel{int(time.time()) % 100000}"
    f = tmp_path / "pets.md"
    f.write_text(f"# Office pets\n\nOur office cat, {name}, eats tuna on Fridays.\n")
    page.set_input_files("#file", str(f))
    page.click("#upload-btn")
    page.wait_for_selector("#upload-msg:has-text('Added')")
    ask(page, f"What does {name} eat on Fridays?")
    assert "tuna" in page.text_content("#answer-text")
    page.click("#doc-list li:has-text('Office pets') button")
    page.wait_for_selector("#doc-list li:has-text('Office pets')", state="detached")
