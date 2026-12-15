"""Browser test of the main user journeys. Run from backend/:  python tests/e2e.py
Needs: pip install -r requirements-dev.txt && playwright install chromium"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BACKEND = Path(__file__).resolve().parent.parent
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = Path(os.getenv("SHOTS", tempfile.mkdtemp()))

# The test machine has no microphone or speakers, so speech services are simulated.
FAKE_SPEECH = """
window.__spoken = [];
window.SpeechRecognition = window.webkitSpeechRecognition = class {
  start() { setTimeout(() => { const r = [{transcript: 'organise my day'}]; r.isFinal = true;
    this.onresult?.({results: [r]}); this.onend?.(); }, 200); }
  stop() {} abort() {}
};
window.speechSynthesis.speak = (u) => window.__spoken.push(u.text);
window.speechSynthesis.cancel = () => {};
"""


def main():
    env = {**os.environ, "ARIA_DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "offline", "DATABASE_URL": ""}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
                              cwd=BACKEND, env=env, stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health")
                break
            except OSError:
                time.sleep(0.25)
        run()
    finally:
        server.terminate()


def run():
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 850}, timezone_id="Asia/Kolkata")
        page.add_init_script(FAKE_SPEECH)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and "401" not in m.text and errors.append(m.text))
        page.on("dialog", lambda d: d.accept())
        page.set_default_timeout(8000)
        expect.set_options(timeout=8000)

        def step(name):
            print("PASS", name)

        def nav(label):
            page.get_by_role("navigation").get_by_role("link", name=label).click()
            expect(page.get_by_role("navigation").get_by_role("link", name=label)).to_have_attribute("aria-current", "page")

        page.goto(BASE)
        page.get_by_label("Your name").fill("Asha")
        page.get_by_label("Email").fill("asha@example.com")
        page.get_by_label("Password").fill("demo-password-1")
        page.get_by_role("button", name="Create account", exact=True).click()
        step("register")

        answers = ["My name is Asha. I'm a computer science student. I live in Pune.",
                   "I wake up at 7am. I study best from 9am to 11pm.",
                   "My goal is to get a software internship.", "I love music.",
                   "Explain things step by step.", ""]
        for answer in answers:
            expect(page.get_by_text("Question ")).to_be_visible()
            page.locator("textarea").fill(answer)
            page.get_by_role("button", name="Next").click()
        expect(page.get_by_text("Here's what I understood")).to_be_visible()
        page.screenshot(path=SHOTS / "onboarding.png")
        page.get_by_role("button", name="Save and open ARIA").click()
        expect(page.get_by_role("heading", name="Asha")).to_be_visible()
        step("onboarding")

        nav("Tasks")
        page.get_by_label("New task").fill("Revise operating systems")
        page.get_by_role("button", name="Add task").click()
        expect(page.get_by_text("Revise operating systems")).to_be_visible()
        step("add task")

        nav("ARIA Chat")
        box = page.get_by_label("Message ARIA")
        box.fill("remind me to submit the form in 2 hours")
        box.press("Enter")
        page.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("executed")).to_be_visible()
        box.fill("add task practise DSA tomorrow, high priority")
        box.press("Enter")
        page.get_by_role("button", name="Approve").click()
        expect(page.get_by_role("button", name="Undo")).to_have_count(2)
        page.screenshot(path=SHOTS / "chat.png")
        step("chat actions need approval then run")

        nav("My Schedule")
        tomorrow = page.evaluate("new Date(Date.now()+86400000).toLocaleDateString('en-CA')")
        page.get_by_label("Day", exact=True).fill(tomorrow)
        page.get_by_role("button", name="Organise this day").click()
        page.get_by_role("button", name="Add to timetable").click()
        expect(page.get_by_text("planned", exact=True)).to_have_count(2)
        page.screenshot(path=SHOTS / "schedule.png")
        step("organise day and save")

        nav("My Progress")
        page.get_by_label("New goal").fill("Finish DSA sheet")
        page.get_by_role("button", name="Add goal").click()
        expect(page.get_by_text("Finish DSA sheet")).to_be_visible()
        page.get_by_label("New habit").fill("Read 20 minutes")
        page.get_by_role("button", name="Add habit").click()
        page.get_by_label("Done today: Read 20 minutes").click()
        expect(page.get_by_text("1 day streak")).to_be_visible()
        step("goals and habits")

        nav("Wellness")
        page.get_by_label("Amount").fill("3")
        page.get_by_role("button", name="Log", exact=True).click()
        expect(page.get_by_text("3 glasses of water")).to_be_visible()
        nav("Finance")
        page.get_by_label("Monthly budget").fill("5000")
        page.get_by_role("button", name="Save budget").click()
        expect(page.get_by_text("Spent ₹0 of ₹5,000")).to_be_visible()  # wait for the page to redraw
        page.get_by_label("Amount").fill("250")
        page.get_by_label("Category").fill("food")
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_text("Spent ₹250 of ₹5,000")).to_be_visible()
        step("wellness and finance")

        nav("Profile")
        expect(page.get_by_text("Is a computer science student")).to_be_visible()
        expect(page.get_by_text("Studying best")).to_have_count(0)
        page.screenshot(path=SHOTS / "profile.png", full_page=True)
        step("profile shows memories")

        nav("Home")
        expect(page.get_by_role("heading", name="Asha")).to_be_visible()
        page.screenshot(path=SHOTS / "home.png")
        page.get_by_role("button", name="Talk to ARIA").click()
        page.get_by_role("button", name="Start or interrupt").click()
        expect(page.locator(".voice .said")).to_contain_text("ARIA:")
        assert page.evaluate("window.__spoken.length") == 1
        page.screenshot(path=SHOTS / "voice.png")
        page.get_by_role("button", name="Close").click()
        step("voice flow (simulated speech engine)")

        page.evaluate("""fetch('/api/reminders', {method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({text:'Stretch now', due_at:'2020-01-01T09:00:00'})})""")
        page.reload()
        expect(page.get_by_text("⏰ Stretch now")).to_be_visible()
        page.get_by_role("button", name="Done", exact=True).click()
        step("due reminder alert and persistence after reload")

        nav("Settings")
        page.get_by_label("Theme").select_option("light")
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.screenshot(path=SHOTS / "settings-light.png")
        step("settings and theme")

        page.set_viewport_size({"width": 390, "height": 844})
        for route in ["home", "chat", "schedule", "tasks", "progress", "wellness", "finance", "profile", "settings"]:
            page.goto(f"{BASE}/#{route}")
            expect(page.locator("main h1")).to_be_visible()
            page.wait_for_timeout(150)
            overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            assert overflow <= 1, f"{route} overflows by {overflow}px on a phone"
            if route in ("home", "chat"):
                page.screenshot(path=SHOTS / f"phone-{route}.png")
        step("phone layout has no sideways scroll")
        browser.close()
    assert not errors, errors
    print("All browser journeys passed. Screenshots:", SHOTS)


if __name__ == "__main__":
    main()
