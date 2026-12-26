"""Tipsy Hub: a Windows app that creates characters on tipsy.chat using Opera GX."""
import hashlib, json, os, re, shutil, subprocess, sys, time, urllib.request
from pathlib import Path
import tkinter as tk
from collections import Counter
from tkinter import filedialog, messagebox, ttk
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
ITEMS = ("characters.json", "tags.json", "settings.json", "images", "profile")

TAG_COUNT = 5
TAGS = ("Action,Angst,Anime,AnyPOV,Best Friend,Bittersweet,Cheating,Crime,Dark Fantasy,Dark Romance,"
        "Delinquent,Demon,Dragon,Enemy to Lovers,Fae,Fan-made,Fantasy,Female POV,Femboy,Feral,Fictional,"
        "Furry,Game,Healing,Hero,Historical,Horror,Humor,Identity Reveal,Intrigue,Jealousy,Kuudere,LGBTQ+,"
        "Lore,Mafia,Magical,Male POV,Married Partner,MLM,Monster,Morally Grey,Multiple,Muscle,Mystery,"
        "Non-human,OC,Office,Omegaverse,Protective,Realistic,Romantic,Royal Court,RPG,Sarcastic,Scenario,"
        "Second Chance,Showbiz,Soulmate,Tsundere,Twins,Vampire,Vanilla,Villain,Werewolf,Wholesome,WLW,"
        "Yandere").split(",")
CHOICES = {"gender": ("Male", "Female", "Non-binary"), "visibility": ("Public", "Private"),
           "rating": ("Limited", "Limitless")}
PLACEHOLDERS = {"name": "A title or character name", "background": "Define your characters",
                "description": "Introduce your character", "opening": "Write the opening scenario",
                "tagline": "Write a catchy tagline"}


def missing(char):
    need = [*PLACEHOLDERS, *CHOICES, "avatar", "adult"]
    return [k for k in need if not char.get(k)]


def count_tags(data, counts, under_tag=False):
    """Walk the site's JSON and count known tag names found under 'tag' keys."""
    if isinstance(data, dict):
        for key, value in data.items():
            count_tags(value, counts, under_tag or "tag" in str(key).lower())
    elif isinstance(data, list):
        for value in data:
            count_tags(value, counts, under_tag)
    elif under_tag and isinstance(data, str):
        known = {t.lower(): t for t in TAGS}
        if data.lower() in known:
            counts[known[data.lower()]] += 1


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
        self.chars = load("characters.json", [])
        root.title(f"Tipsy Hub {VERSION}")
        bar = ttk.Frame(root, padding=8)
        bar.pack(fill="x")
        for text, cmd in (("Open browser", self.open), ("Learn tags", self.learn), ("Add", self.add),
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
        self.status["text"] = msg or "Popular tags: " + (", ".join(load("tags.json", [])[:TAG_COUNT]) or "not learned yet")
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
        message = move_data(folder, {"avatar"})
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
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.goto("https://tipsy.chat")

    def learn(self):
        """Count the tags on one load of the front page."""
        if self.running:
            raise RuntimeError("Press Stop first.")
        self.open()
        responses = []
        self.page.on("response", responses.append)
        try:
            self.page.goto("https://tipsy.chat")
            self.page.wait_for_timeout(6000)
        finally:
            self.page.remove_listener("response", responses.append)
        counts = Counter()
        for response in responses:
            if "tipsy" in response.url and "json" in response.headers.get("content-type", ""):
                try:
                    count_tags(response.json(), counts)
                except Exception:
                    pass
        if not counts:
            raise RuntimeError("No tags found. The saved tag list was not changed.")
        save("tags.json", [t for t, _ in counts.most_common(10)])
        self.refresh("Popular tags: " + ", ".join(load("tags.json", [])[:TAG_COUNT]))

    def store(self, char):
        self.chars = [c for c in self.chars if c["name"] != char["name"]] + [char]
        save("characters.json", self.chars)

    def add(self):
        win = tk.Toplevel(self.root)
        win.title("Add character")
        boxes, choices, image = {}, {}, tk.StringVar()
        for key, height in (("name", 1), ("background", 6), ("description", 3),
                            ("opening", 3), ("tagline", 2), ("tags", 1)):
            ttk.Label(win, text=key.title()).pack(anchor="w", padx=8)
            boxes[key] = tk.Text(win, height=height, width=70, wrap="word")
            boxes[key].pack(padx=8)
        boxes["tags"].insert("1.0", ", ".join(load("tags.json", [])[:TAG_COUNT]))
        for key, values in CHOICES.items():
            row = ttk.Frame(win)
            row.pack(anchor="w", padx=8)
            ttk.Label(row, text=key.title(), width=10).pack(side="left")
            choices[key] = tk.StringVar()
            for v in values:
                ttk.Radiobutton(row, text=v, value=v, variable=choices[key]).pack(side="left")
        ttk.Button(win, text="Choose image", command=lambda: image.set(
            filedialog.askopenfilename(parent=win))).pack(pady=4)
        ttk.Label(win, textvariable=image).pack()
        adult = tk.BooleanVar()
        ttk.Checkbutton(win, variable=adult, text="This character is an adult (18+) and I have "
                        "the rights to the content and image").pack()

        def done():
            char = {k: b.get("1.0", "end").strip() for k, b in boxes.items()}
            char.update({k: v.get() for k, v in choices.items()})
            char.update(avatar=image.get(), adult=adult.get())
            if missing(char):
                return messagebox.showwarning("Missing", ", ".join(missing(char)), parent=win)
            if any(c["name"] == char["name"] for c in self.chars):
                return messagebox.showwarning("Add", "That name is already stored.", parent=win)
            char["avatar"] = keep_image(char["avatar"], DATA)
            self.store(char)
            win.destroy()
            self.refresh()

        ttk.Button(win, text="Save", command=lambda: self.safe(done)).pack(pady=8)
        win.grab_set()

    def import_json(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        known = {c["name"] for c in self.chars}
        for c in json.loads(Path(path).read_text("utf-8-sig")):
            if c["name"] not in known:
                if c.get("avatar"):
                    c["avatar"] = keep_image(Path(path).parent / c["avatar"], DATA)
                c.pop("created", None)
                self.store(c)
                known.add(c["name"])
        self.refresh()

    def start(self):
        if self.running:
            return
        for c in self.chars:
            if not c.get("created") and missing(c):
                raise RuntimeError(f"{c['name']} is missing: {', '.join(missing(c))}")
        self.open()
        self.review = messagebox.askyesno("Create", "Check each character before it is submitted?")
        self.running = True
        self.next()

    def stop(self):
        self.running = False
        self.refresh("Stopped.")

    def fill(self, char):
        page = self.page
        page.goto("https://tipsy.chat/create")

        def pick(text):
            page.get_by_text(text, exact=True).first.click()

        pick("Character")
        try:
            with page.expect_file_chooser(timeout=8000) as chooser:
                page.get_by_text("Create Avatar").click()
            chooser.value.set_files(str(DATA / char["avatar"]))
        except Exception:
            messagebox.showinfo("Image", f"Add the image in the browser, then press OK:\n{DATA / char['avatar']}")
        for key, hint in PLACEHOLDERS.items():
            page.get_by_placeholder(hint).fill(char[key])
        for key in CHOICES:
            pick(char[key])
        tags = [t.strip() for t in char.get("tags", "").split(",") if t.strip()]
        for tag in (tags or load("tags.json", [])[:TAG_COUNT])[:10]:
            pick(tag)
        try:
            page.get_by_role("checkbox").last.check(timeout=5000)
        except Exception:
            page.get_by_text("I confirm that any character").click()

    def next(self):
        if not self.running:
            return
        char = next((c for c in self.chars if not c.get("created")), None)
        if not char:
            self.running = False
            return self.refresh("All characters created.")
        self.refresh(f"Creating {char['name']}...")
        self.fill(char)
        if self.review and not messagebox.askokcancel("Review", f"Submit {char['name']}?"):
            return self.stop()
        if not self.running:
            return
        self.page.get_by_text("Create", exact=True).last.click()
        self.page.wait_for_timeout(5000)
        if not messagebox.askyesno("Result", f"Was {char['name']} created on the site?"):
            return self.stop()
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
