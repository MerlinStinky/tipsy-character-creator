"""Tipsy Hub: a Windows app that creates characters on tipsy.chat using Opera GX."""
import hashlib, json, os, re, shutil, subprocess, sys, time, urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import truststore
from playwright.sync_api import sync_playwright

truststore.inject_into_ssl()          # verify HTTPS the way Windows does

try:
    from version import REPO, VERSION      # written by the GitHub build
except ImportError:
    REPO, VERSION = "", "dev"

HOME = Path(os.environ.get("APPDATA", Path.home())) / "TipsyHub"
HOME.mkdir(exist_ok=True)
POINTER = HOME / "location.json"      # remembers the chosen data folder
DATA = Path(json.loads(POINTER.read_text("utf-8"))) if POINTER.exists() else HOME
ITEMS = ("characters.json", "steps.json", "settings.json", "images", "profile")

RECORDER = """
if (!window.__hubRecorder) window.__hubRecorder = true, window.addEventListener('click', e => {
  const el = e.target.closest('button,a,input,textarea,select,label,[role],[contenteditable=true]') || e.target;
  const q = s => JSON.stringify(s);
  let sel = null;
  for (const a of ['data-testid', 'name', 'placeholder', 'aria-label']) {
    const v = el.getAttribute(a);
    const s = v && `${el.tagName.toLowerCase()}[${a}=${q(v)}]`;
    if (s && document.querySelectorAll(s).length === 1) { sel = s; break; }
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


def load(name, default):
    f = DATA / name
    return json.loads(f.read_text("utf-8")) if f.exists() else default


def save(name, value):
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2), "utf-8")
    tmp.replace(DATA / name)


def keep_image(path, folder):
    """Copy an image into the data folder and return its relative path."""
    source = DATA / path              # absolute paths stay as they are
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    name = f"images/{digest}{source.suffix}"
    (folder / "images").mkdir(exist_ok=True)
    if not (folder / name).exists():
        shutil.copy2(source, folder / name)
    return name


def move_data(new, upload_keys):
    """Copy everything, switch to the new folder, then remove the old copy."""
    global DATA
    old, new = DATA.resolve(), Path(new).resolve()
    if new == old:
        return ""
    if old in new.parents:
        raise RuntimeError("Choose a folder outside the current data folder.")
    if any((new / item).exists() for item in ITEMS):
        raise RuntimeError("That folder already has hub data. Choose an empty one.")
    new.mkdir(parents=True, exist_ok=True)
    chars, missing = load("characters.json", []), 0
    try:
        for item in ITEMS:
            source = old / item
            if source.is_dir():
                shutil.copytree(source, new / item)
            elif source.exists():
                shutil.copy2(source, new / item)
        for char in chars:            # pull in images saved outside the folder
            for key in upload_keys:
                if char.get(key):
                    if (DATA / char[key]).is_file():
                        char[key] = keep_image(char[key], new)
                    else:
                        missing += 1
        (new / "characters.json").write_text(json.dumps(chars, indent=2), "utf-8")
        POINTER.write_text(json.dumps(str(new)), "utf-8")
    except Exception:
        for item in ITEMS:            # undo the partial copy; old data is untouched
            target = new / item
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
        raise
    DATA = new
    notes = [f"{missing} image(s) could not be found."] if missing else []
    for item in ITEMS:
        try:
            source = old / item
            if source.is_dir():
                shutil.rmtree(source)
            else:
                source.unlink(missing_ok=True)
        except OSError:
            notes.append(f"Delete the old {item} in {old} yourself.")
    return "\n".join([f"Data moved to {new}"] + notes)


def find_opera():
    saved = load("settings.json", {}).get("opera")
    if saved and Path(saved).exists():
        return saved
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", "")):
        for sub in ("Programs/Opera GX", "Opera GX"):
            root = Path(base) / sub
            versions = sorted(root.glob("[0-9]*/opera.exe"),
                              key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)])
            if versions:
                return str(versions[-1])
            if (root / "opera.exe").exists():
                return str(root / "opera.exe")
    path = filedialog.askopenfilename(title="Find Opera GX (opera.exe)", filetypes=[("Program", "*.exe")])
    if path:
        save("settings.json", {"opera": path})
    return path


class Hub:
    def __init__(self, root):
        self.root, self.page, self.ctx, self.running = root, None, None, False
        self.pw = sync_playwright().start()
        self.steps = load("steps.json", [])
        self.chars = load("characters.json", [])
        root.title(f"Tipsy Hub {VERSION}")
        bar = ttk.Frame(root, padding=8)
        bar.pack(fill="x")
        for text, cmd in (("Open browser", self.open), ("Teach", self.teach), ("Add", self.add),
                          ("Import", self.import_json), ("Create pending", self.start),
                          ("Stop", self.stop), ("Data folder", self.move), ("Update", self.update)):
            ttk.Button(bar, text=text, command=lambda c=cmd: self.safe(c)).pack(side="left", padx=2)
        self.table = ttk.Treeview(root, columns=("name", "status"), show="headings", height=14)
        for col in ("name", "status"):
            self.table.heading(col, text=col.title())
        self.table.pack(fill="both", expand=True, padx=8)
        self.status = ttk.Label(root, padding=8)
        self.status.pack(fill="x")
        self.refresh()

    def safe(self, fn):
        try:
            fn()
        except Exception as e:
            self.running = False
            messagebox.showerror("Tipsy Hub", str(e))

    def refresh(self, msg=""):
        self.table.delete(*self.table.get_children())
        for c in self.chars:
            self.table.insert("", "end", values=(c["name"], c.get("created") or "pending"))
        self.status["text"] = msg or f"Learned steps: {len(self.steps)}"
        self.root.update()

    def move(self):
        if self.running:
            raise RuntimeError("Press Stop first.")
        folder = filedialog.askdirectory(title="Choose an empty folder for your data")
        if not folder:
            return
        if self.ctx:                  # Opera locks its profile while open
            self.ctx.close()
            self.ctx = self.page = None
        uploads = {s["key"] for s in self.steps if s["action"] == "upload"}
        message = move_data(folder, uploads)
        if message:
            self.chars = load("characters.json", [])
            self.refresh(f"Data folder: {DATA}")
            messagebox.showinfo("Data folder", message)

    def open(self):
        if self.page and not self.page.is_closed():
            return
        if self.ctx:
            self.ctx.close()
        exe = find_opera()
        if not exe:
            raise RuntimeError("Opera GX was not found.")
        self.ctx = self.pw.chromium.launch_persistent_context(
            str(DATA / "profile"), executable_path=exe, headless=False,
            chromium_sandbox=True, no_viewport=True)
        self.ctx.add_init_script(RECORDER)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.goto("https://tipsy.chat")

    def arm(self):
        """Put the click recorder in every open tab and clear old clicks."""
        for page in self.ctx.pages:
            try:
                page.evaluate(RECORDER)
                page.evaluate("sessionStorage.removeItem('__last')")
            except Exception:
                pass                        # internal browser pages refuse scripts

    def clicked(self):
        """Return the selector clicked in any tab, and switch to that tab."""
        for page in self.ctx.pages:
            try:
                sel = page.evaluate("sessionStorage.getItem('__last')")
            except Exception:
                continue
            if sel:
                self.page = page
                return sel

    def teach(self):
        self.running = False
        self.open()
        messagebox.showinfo("Teach", "Log in, open the Create Character form, then press OK.")
        tabs = [p for p in self.ctx.pages if "tipsy.chat" in p.url]
        if not tabs:
            raise RuntimeError("Open the Tipsy form in the hub's Opera window first.")
        self.page = next((p for p in tabs if "/create" in p.url), tabs[-1])
        steps = [{"action": "goto", "url": self.page.url}]
        while True:
            action = simpledialog.askstring("Teach", "Next step: fill, upload, click or done")
            if action is None:
                return                      # cancelled: keep the old steps
            action = action.strip().lower()
            if action == "done":
                break
            if action not in ("fill", "upload", "click"):
                continue
            key = None
            if action != "click":
                key = simpledialog.askstring("Teach", "Field name (name, intro, greeting...)")
                if not key:
                    continue
            self.arm()
            messagebox.showinfo("Teach", "Click it in the browser (type a value if it is a text box), then press OK.")
            sel = self.clicked()
            if sel:
                steps.append({"action": action, "selector": sel, "key": key})
            else:
                messagebox.showwarning("Teach", "No click detected. Try that step again.")
        if not any(s["action"] == "click" for s in steps):
            raise RuntimeError("Record the final Create button as a click step.")
        self.steps = steps
        save("steps.json", steps)
        made = simpledialog.askstring("Teach", "Name of the character you just created (blank if none)")
        if made:
            self.store({"name": made, "created": time.strftime("%Y-%m-%d %H:%M")})
        self.refresh()

    def store(self, char):
        self.chars = [c for c in self.chars if c["name"] != char["name"]] + [char]
        save("characters.json", self.chars)

    def add(self):
        if not self.steps:
            raise RuntimeError("Use Teach first so the hub knows the fields.")
        fields = {"name": "fill"}
        fields.update({s["key"]: s["action"] for s in self.steps if s["key"]})
        char = {}
        for key, action in fields.items():
            if action == "upload":
                value = filedialog.askopenfilename(title=key)
                value = value and keep_image(value, DATA)
            else:
                value = simpledialog.askstring("Add character", key)
            if not value:
                return
            char[key] = value
        if any(c["name"] == char["name"] for c in self.chars):
            raise RuntimeError("That name is already stored.")
        self.store(char)
        self.refresh()

    def import_json(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        known = {c["name"] for c in self.chars}
        for c in json.loads(Path(path).read_text("utf-8-sig")):
            if c["name"] not in known:
                for s in self.steps:        # make image paths absolute
                    if s["action"] == "upload" and c.get(s["key"]):
                        c[s["key"]] = keep_image(Path(path).parent / c[s["key"]], DATA)
                c.pop("created", None)
                self.store(c)
                known.add(c["name"])
        self.refresh()

    def start(self):
        if self.running:
            return
        if not self.steps:
            raise RuntimeError("Use Teach first.")
        self.open()
        self.review = messagebox.askyesno("Create", "Check each character before it is submitted?")
        self.running = True
        self.next()

    def stop(self):
        self.running = False
        self.refresh("Stopped.")

    def next(self):
        if not self.running:
            return
        char = next((c for c in self.chars if not c.get("created")), None)
        if not char:
            self.running = False
            return self.refresh("All characters created.")
        self.refresh(f"Creating {char['name']}...")
        last = max(i for i, s in enumerate(self.steps) if s["action"] == "click")
        for i, step in enumerate(self.steps):
            if step["action"] == "goto":
                self.page.goto(step["url"])
                continue
            target = self.page.locator(step["selector"]).first
            if step["action"] == "fill":
                target.fill(char[step["key"]])
            elif step["action"] == "upload":
                with self.page.expect_file_chooser() as chooser:
                    target.click()
                chooser.value.set_files(str(DATA / char[step["key"]]))
            else:
                if i == last and self.review:
                    if not messagebox.askokcancel("Review", f"Submit {char['name']}?"):
                        return self.stop()
                target.click()
            self.page.wait_for_timeout(1000)
            self.root.update()
            if not self.running:
                return
        self.page.wait_for_timeout(5000)
        char["created"] = time.strftime("%Y-%m-%d %H:%M")
        save("characters.json", self.chars)
        self.refresh("Waiting 20 seconds before the next one...")
        self.root.after(20000, lambda: self.safe(self.next))

    def update(self, quiet=False):
        if not REPO or not getattr(sys, "frozen", False):
            if not quiet:
                messagebox.showinfo("Update", "Updates work in the downloaded .exe only.")
            return
        url = f"https://api.github.com/repos/{REPO}/releases/latest"
        with urllib.request.urlopen(url, timeout=10) as r:
            release = json.load(r)
        if release["tag_name"] == VERSION or self.running:
            if not quiet:
                messagebox.showinfo("Update", "Nothing to install right now.")
            return
        if not messagebox.askyesno("Update", f"Install {release['tag_name']}?"):
            return
        asset = next(a for a in release["assets"] if a["name"] == "TipsyHub.exe")
        exe = Path(sys.executable)
        new, old = exe.with_suffix(".new"), exe.with_suffix(".old")
        urllib.request.urlretrieve(asset["browser_download_url"], new)
        digest = asset.get("digest")
        if digest and digest != "sha256:" + hashlib.sha256(new.read_bytes()).hexdigest():
            raise RuntimeError("Download was corrupted. Try again.")
        if self.ctx:
            self.ctx.close()
        exe.replace(old)                    # Windows allows renaming a running exe
        new.replace(exe)
        subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        self.root.destroy()


if __name__ == "__main__":
    try:
        Path(sys.executable).with_suffix(".old").unlink(missing_ok=True)
    except OSError:
        pass
    root = tk.Tk()
    root.geometry("720x420")
    if not DATA.is_dir():
        messagebox.showerror("Tipsy Hub", f"Data folder not found: {DATA}\nReconnect the drive and try again.")
        sys.exit(1)
    hub = Hub(root)

    def check():
        try:
            hub.update(quiet=True)
        except Exception:
            hub.status["text"] = "Could not check for updates."

    root.after(500, check)
    root.mainloop()
