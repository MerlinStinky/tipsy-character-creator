#!/usr/bin/env python3
"""Create characters on tipsy.chat from characters.json.

Needs Google Chrome or Microsoft Edge. Keep characters.json next to the program.
Teach:   python tipsy_characters.py teach     (once)
Create:  python tipsy_characters.py run       (add --auto to skip the review pause)

characters.json example (all characters must be adults):
[
  {"name": "Mara", "intro": "A lighthouse keeper.", "personality": "Dry, kind, 34.",
   "greeting": "You're out late.", "avatar": "mara.png"}
]
"""
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

PROFILE = "tipsy_profile"          # keeps you logged in between runs
STEPS = Path("steps.json")
CHARS = Path("characters.json")
DONE = Path("done.json")
DELAY = 20                         # seconds between characters

# Records a selector for whatever you click.
RECORDER = """
document.addEventListener('click', e => {
  const el = e.target.closest('button,a,input,textarea,select,label,[role],[contenteditable=true]') || e.target;
  const q = s => JSON.stringify(s);
  let sel = null;
  for (const a of ['data-testid', 'name', 'placeholder', 'aria-label']) {
    const v = el.getAttribute(a);
    if (v) { const s = `${el.tagName.toLowerCase()}[${a}=${q(v)}]`;
             if (document.querySelectorAll(s).length === 1) { sel = s; break; } }
  }
  const text = (el.innerText || '').trim();
  if (!sel && text && text.length < 30 && !el.matches('textarea,[contenteditable=true]'))
    sel = `${el.tagName.toLowerCase()}:text-is(${q(text)})`;
  if (!sel) {
    const path = [];
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      const i = [...n.parentElement.children].filter(c => c.tagName === n.tagName).indexOf(n) + 1;
      path.unshift(`${n.tagName.toLowerCase()}:nth-of-type(${i})`);
    }
    sel = 'body > ' + path.join(' > ');
  }
  sessionStorage.setItem('__last', sel);
}, true);
"""


def teach(page):
    input("Log in, open the Create Character form, then press Enter here.")
    steps = [{"action": "goto", "url": page.url}]
    print("\nFor each step, in order, type one of:\n"
          "  fill <key>     a text box (key matches characters.json, e.g. fill name)\n"
          "  upload <key>   an image upload button\n"
          "  click          a button, tab, tag or toggle\n"
          "  done           after the final Create/Publish click\n")
    while (cmd := input("step> ").split()) != ["done"]:
        if not cmd or cmd[0] not in ("fill", "upload", "click") or (cmd[0] != "click" and len(cmd) != 2):
            print("Not understood.")
            continue
        page.evaluate("sessionStorage.removeItem('__last')")
        input("  Now click it in the browser, then press Enter.")
        sel = page.evaluate("sessionStorage.getItem('__last')")
        if not sel:
            print("  No click detected, try again.")
            continue
        steps.append({"action": cmd[0], "selector": sel, "key": cmd[1] if len(cmd) > 1 else None})
        print("  saved:", sel)
    STEPS.write_text(json.dumps(steps, indent=2))
    print("Saved to", STEPS)


def run(page, auto):
    steps = json.loads(STEPS.read_text())
    done = json.loads(DONE.read_text()) if DONE.exists() else []
    last_click = max(i for i, s in enumerate(steps) if s["action"] == "click")

    for char in json.loads(CHARS.read_text(encoding="utf-8")):
        if char["name"] in done:
            continue
        print("Creating", char["name"])
        for i, step in enumerate(steps):
            if step["action"] == "goto":
                page.goto(step["url"])
                continue
            target = page.locator(step["selector"]).first
            if step["action"] == "fill":
                target.fill(char[step["key"]])
            elif step["action"] == "upload":
                with page.expect_file_chooser() as chooser:
                    target.click()
                chooser.value.set_files(char[step["key"]])
            else:
                if i == last_click and not auto:
                    input("  Check the form, then press Enter to submit (Ctrl+C to stop).")
                target.click()
            page.wait_for_timeout(1000)
        page.wait_for_timeout(5000)
        done.append(char["name"])
        DONE.write_text(json.dumps(done))
        time.sleep(DELAY)


def launch(p):
    for channel in ("chrome", "msedge"):
        try:
            return p.chromium.launch_persistent_context(PROFILE, headless=False, channel=channel)
        except Exception as e:
            error = e
    sys.exit(f"Could not start Chrome or Edge: {error}")


def main():
    # Work from the program's own folder, including when double-clicked.
    exe = sys.executable if getattr(sys, "frozen", False) else __file__
    os.chdir(Path(exe).resolve().parent)
    mode = sys.argv[1] if len(sys.argv) > 1 else input("Type teach or run: ").strip()
    if mode not in ("teach", "run"):
        sys.exit(__doc__)
    with sync_playwright() as p:
        ctx = launch(p)
        ctx.add_init_script(RECORDER)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://tipsy.chat")
        try:
            teach(page) if mode == "teach" else run(page, "--auto" in sys.argv)
        finally:
            ctx.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Error:", e)
    finally:
        if len(sys.argv) == 1:
            input("Press Enter to close.")
