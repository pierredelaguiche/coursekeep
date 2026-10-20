#!/usr/bin/env python3
"""
moodle_sync.py - pick which Moodle files to download into your module folders.

Run it, tick the files you want in the list (arrows + Enter), choose Download.
Files you don't tick stay "pending" and are offered again next time.
Files you already have are recognised and marked as downloaded automatically.
Only needs Python 3.8+ (standard library). Setup: see README.md
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "moodle_sync.config.json"
TOKEN_PATH = HERE / ".moodle_token"
STATE_PATH = HERE / ".moodle_sync_state.json"
# Files land in <module folder>/<category folder>/<file>. Order matters: first match wins.
# Folder "." means the module folder itself. Names match your existing layout (Lectures, Coursework, Exams...).
DEFAULT_CATEGORIES = {
    ".":          ["handbook", "module guide", "module descriptor"],
    "Exams":      ["exam", "exams", "mock", "past paper", "past papers"],
    "Ethics":     ["ethics", "ethical", "consent", "information sheet", "participant"],
    "Workshops":  ["workshop", "lab", "practical", "tutorial", "seminar", "exercise", "worksheet", "problem sheet"],
    "Coursework": ["coursework", "assignment", "assessment", "dissertation", "proposal", "specification", "specs", "cw"],
    "Lectures":   ["lecture", "slides", "lec"],
    "Examples":   ["past project", "previous project", "example project", "exemplar", "past dissertation"],
}
FALLBACK = "Other"
NUMBERED_LECTURE = re.compile(r"^\d{1,2}\s")   # e.g. "00 intro", "01 QualityScalability" -> Lectures
DEFAULT_WEEK_RULE = {"threshold": 3, "categories": ["Workshops", "Lectures"]}
ADOPT_MIN_SIZE = 10_000  # same-size local file >= this many bytes counts as "already have it"
VERSIONS_DIR = "_old_versions"


# ---------- helpers ----------
def safe(name, fallback="untitled"):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")
    return (name or fallback)[:120]


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def get_token():
    tok = os.environ.get("MOODLE_TOKEN")
    if tok:
        return tok.strip()
    if TOKEN_PATH.exists():
        return TOKEN_PATH.read_text().strip()
    sys.exit("No token found. Put it in .moodle_token or set MOODLE_TOKEN (see README).")


class Moodle:
    def __init__(self, base, token):
        self.base = base.rstrip("/")
        self.token = token

    def call(self, fn, **params):
        params.update(wstoken=self.token, wsfunction=fn, moodlewsrestformat="json")
        url = f"{self.base}/webservice/rest/server.php"
        data = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=data)
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read().decode("utf-8"))
        if isinstance(out, dict) and "exception" in out:
            raise RuntimeError(f"{fn}: {out.get('errorcode')} - {out.get('message')}")
        return out

    def download(self, fileurl, dest):
        sep = "&" if "?" in fileurl else "?"
        url = f"{fileurl}{sep}token={urllib.parse.quote(self.token)}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
        tmp.replace(dest)


def _norm(text):
    return re.sub(r"[_\-.\s]+", " ", (text or "").lower()).strip()


def classify(categories, *texts):
    """Return the category folder for a file. Texts are checked in priority order
    (file name, activity name, section name); the first text with a keyword hit wins."""
    for text in texts:
        t = _norm(text)
        for folder, kws in categories.items():
            for k in kws:
                if re.search(r"(?<![a-z])" + re.escape(k) + r"(?:s|es)?(?![a-z])", t):
                    return folder
    if NUMBERED_LECTURE.match(_norm(texts[0] if texts else "")):
        return "Lectures"
    return FALLBACK


def sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def build_index(folder):
    """size -> [paths] for every real file already inside a module folder."""
    idx = {}
    if folder.exists():
        for p in folder.rglob("*"):
            rel = p.relative_to(folder).parts
            if p.is_file() and not any(x.startswith((".", "_")) for x in rel):
                idx.setdefault(p.stat().st_size, []).append(p)
    return idx


def match_folder(course, folders):
    """Match a Moodle course to a local module folder via module code (e.g. LZSCC.323)."""
    text = f"{course.get('shortname','')} {course.get('fullname','')}"
    codes = re.findall(r"[A-Z]{3,5}\.?\d{3}", text.upper())
    for code in codes:
        norm = code.replace(".", "")
        for f in folders:
            if f.name.upper().replace(".", "").startswith(norm):
                return f
    return None


def cmd_get_token(base):
    """Obtain a mobile-service token through Moodle's browser launch flow (works with SSO logins)."""
    import base64, hashlib, secrets
    base = base.rstrip("/")
    passport = secrets.token_hex(6)
    url = f"{base}/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport={passport}"
    print("1. Open this link in your browser (logged in to Moodle):\n\n   " + url + "\n")
    print("2. Moodle redirects to an address starting with  moodlemobile://token=...")
    print("   The browser can't open it, so copy that address instead:")
    print("   - Page shows an 'Open in app'/'Go' link -> right-click it -> Copy link address; or")
    print("   - DevTools (Cmd+Opt+I) > Network tab (tick 'Preserve log') BEFORE opening the link,")
    print("     click the 'launch.php' request > Response Headers > 'location'.\n")
    raw = input("3. Paste it here: ").strip()
    m = re.search(r"token=([^\s&]+)", raw)
    b = urllib.parse.unquote(m.group(1) if m else raw)
    try:
        decoded = base64.b64decode(b + "=" * (-len(b) % 4)).decode()
    except Exception:
        sys.exit("Could not decode that. Make sure you pasted the full moodlemobile://token=... address.")
    parts = decoded.split(":::")
    if len(parts) < 2:
        sys.exit("Unexpected format; no token found in that string.")
    if parts[0] != hashlib.md5((base + passport).encode()).hexdigest():
        print("Warning: handshake check did not match (link may be from an earlier attempt). Trying the token anyway.")
    TOKEN_PATH.write_text(parts[1] + "\n")
    os.chmod(TOKEN_PATH, 0o600)
    print(f"Saved token to {TOKEN_PATH.name}. Now run: python3 moodle_sync.py --list-courses")


def save_state(state):
    STATE_PATH.write_text(json.dumps(state, indent=1))


# ---------- scan / pick / download ----------
def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def week_counts(state, course_id, folder, cats):
    """(category, section) -> [state keys] of files we downloaded from Moodle into <folder>/<category>/...
    (files you already had, 'adopted', are never counted or moved)."""
    out = {}
    for k, v in state.items():
        if not k.startswith(f"{course_id}:") or v.get("adopted") or "section" not in v or v.get("status") in ("pending", "ignored"):
            continue
        try:
            parts = Path(v["path"]).relative_to(folder).parts
        except ValueError:
            continue
        if len(parts) < 2 or parts[0] not in cats or VERSIONS_DIR in parts:
            continue
        out.setdefault((parts[0], v["section"]), []).append(k)
    return out


WEEK_DIR = re.compile(r"^week[\s_\-]*0*(\d+)$", re.I)


def week_dir(folder, cat, section):
    """<module>/<category>/Week NN. An existing folder for that week ('Week 1', 'week_01', ...) is reused."""
    base = folder / cat
    if base.is_dir():
        for d in sorted(base.iterdir()):
            m_ = WEEK_DIR.match(d.name)
            if d.is_dir() and m_ and int(m_.group(1)) == section:
                return d
    return base / f"Week {section:02d}"


README_MARK = "<!-- generated by moodle-tool: delete this line if you want to edit this file yourself -->"


def write_structure_readme(root, categories, week_rule, course_folders):
    """One README at the top of the Y3 folder explaining the layout below it. Never overwrites a README you edited
    (it only rewrites files that still carry the generated marker)."""
    path = root / "README.md"
    if path.exists() and README_MARK not in path.read_text(encoding="utf-8", errors="ignore"):
        return False
    cats = "\n".join(f"- `{c if c != '.' else '(module folder itself)'}`: files whose name or activity mentions "
                     f"{', '.join(repr(k) for k in kws[:6])}" for c, kws in categories.items())
    wk = ", ".join(week_rule["categories"])
    mods = "\n".join(f"- `{p.name}`" for p in sorted(set(course_folders.values()), key=lambda p: p.name)) or "- (none yet)"
    text = f"""{README_MARK}
# Y3 folder structure

Filled by `moodle-tool` from Moodle. Only this top-level README exists; the folders below do not carry their own.

```
Y3/
  <module code and name>/          one folder per module (matched to Moodle by module code)
    <Category>/                    Lectures, Workshops, Coursework, Exams, ...
      Week NN/                     appears once {week_rule['threshold']}+ files of one week land in {wk}
        file.pdf
    formatted txt/                 text extracted from PDFs by the Read button (generated)
    _old_versions/                 earlier copies kept when Moodle updates a file
```

## Categories
{cats}
- `{FALLBACK}`: anything that matches none of the above

## Rules
- Before a Moodle file counts as new, the whole module folder is searched for a copy (same name, or same size).
  A copy anywhere in the module folder is marked downloaded and is never downloaded again.
- Files you move to another folder inside the module are followed; they are not downloaded again.
- Ignored files stay listed under Ignored and are skipped. Local-only files are yours; the tool never touches them.
- Week folders use Moodle's section number. An existing folder such as `Week 1` or `week_01` is reused.

## Modules found
{mods}
"""
    path.write_text(text, encoding="utf-8")
    return True


def regroup(state, course_folders, rule, dry_run=False):
    """Once a category has >= threshold files from the same week, move that week's (flat) files into
    '<category>/Week NN/'. Returns the number of files moved."""
    if rule["threshold"] <= 0:
        return 0
    moved = 0
    for cid, folder in course_folders.items():
        for (cat, secn), keys in sorted(week_counts(state, cid, folder, rule["categories"]).items()):
            if secn == 0 or len(keys) < rule["threshold"]:
                continue
            wdir = week_dir(folder, cat, secn)
            for k in keys:
                p = Path(state[k]["path"])
                if p.parent != folder / cat or not p.exists():     # only flat, still-present files
                    continue
                dest, n = wdir / p.name, 0
                while dest.exists():
                    n += 1
                    dest = wdir / f"{n}-{p.name}"
                print(f"  ~ {'would group' if dry_run else 'grouped'}  {p.relative_to(folder)}  ->  {dest.relative_to(folder)}")
                if not dry_run:
                    wdir.mkdir(parents=True, exist_ok=True)
                    p.replace(dest)
                    state[k]["path"] = str(dest)
                moved += 1
    return moved


def find_duplicate(index, claimed, fname, size):
    """Look through the WHOLE module folder (any subfolder) for a copy of a Moodle file you already have.
    Order: same size + same name  >  same file name (any size)  >  same size when it is big enough to be unique.
    Files already tied to another Moodle file are skipped."""
    allp = [p for ps in index.values() for p in ps if str(p) not in claimed]
    cands = [p for p in index.get(size, []) if str(p) not in claimed] if size else []
    stem = _norm(Path(fname).stem)
    for p in cands:
        if _norm(p.stem) == stem:
            return p
    for p in allp:
        if p.name.lower() == fname.lower():
            return p
    if cands and size >= ADOPT_MIN_SIZE:
        return cands[0]
    return None


def relocate(state, cid, index):
    """Follow files you moved: a tracked file that is gone from its recorded path but still exists in the
    module folder (same size, same name or >= ADOPT_MIN_SIZE) gets its recorded path updated."""
    claimed = {v["path"] for v in state.values() if v.get("path") and Path(v["path"]).exists()}
    for k, v in state.items():
        if not k.startswith(f"{cid}:") or v.get("status") in ("pending", "ignored") or not v.get("path"):
            continue
        old = Path(v["path"])
        if old.exists():
            continue
        size = v.get("size") or (v.get("sig") or [0, 0])[1]
        cands = [p for p in index.get(size, []) if str(p) not in claimed] if size else []
        same = [p for p in cands if _norm(p.stem) == _norm(old.stem)]
        hit = same[0] if same else (cands[0] if len(cands) == 1 and size >= ADOPT_MIN_SIZE else None)
        if hit:
            print(f"  = followed move  {old.name}  ->  {hit.parent.name}/{hit.name}")
            v["path"] = str(hit)
            claimed.add(str(hit))


def scan(m, courses, folders, state, categories, week_rule, args):
    """Compare Moodle with local state and record every Moodle file in `state`:
         (no 'status') / 'downloaded'  you have it
         'adopted' flag                you already had it; matched to the Moodle file
         'pending'                     new on Moodle, not downloaded yet (path = where it will go)
         'ignored'                     you chose never to download it
    Returns (groups, adopted, unchanged, dirty, course_folders). Nothing is downloaded here."""
    groups, adopted, unchanged, dirty, course_folders = [], 0, 0, False, {}
    now = int(time.time())
    for c in sorted(courses, key=lambda c: c["fullname"]):
        if args.course and args.course.lower() not in (c["fullname"] + c.get("shortname", "")).lower():
            continue
        folder = match_folder(c, folders)
        if folder is None:
            continue
        try:
            sections = m.call("core_course_get_contents", courseid=c["id"])
        except Exception as e:
            print(f"! could not read {c['fullname']}: {e}")
            continue
        course_folders[str(c["id"])] = folder
        index = build_index(folder)
        relocate(state, str(c["id"]), index)
        claimed = {v["path"] for k, v in state.items() if k.startswith(f"{c['id']}:") and v.get("path")
                   and v.get("status") not in ("pending", "ignored") and Path(v["path"]).exists()}
        entries, seen = [], set()
        for sec in sections:
            sec_name = sec.get("name") or ""
            secn = sec.get("section", 0)
            for mod in sec.get("modules", []):
                for ct in mod.get("contents", []) or []:
                    if ct.get("type") != "file" or not ct.get("fileurl"):
                        continue
                    fname = safe(ct["filename"])
                    # stable key: survives Moodle bumping the file revision number in its URL
                    key = f"{c['id']}:{mod.get('id')}:{ct.get('filepath', '/')}{ct['filename']}"
                    seen.add(key)
                    sig = [ct.get("timemodified", 0), ct.get("filesize", 0)]
                    prev = state.get(key)
                    status = (prev or {}).get("status")
                    if status in ("ignored", "pending") or prev is None:
                        hit = find_duplicate(index, claimed, fname, ct.get("filesize", 0))
                        if hit:                  # already somewhere in this module folder -> it is downloaded, not new/ignored
                            claimed.add(str(hit))
                            state[key] = {"sig": sig, "path": str(hit), "adopted": True, "section": secn,
                                          "moodle_name": mod.get("name") or "", "sec_name": sec_name, "size": ct.get("filesize", 0)}
                            adopted += 1
                            continue
                    if status == "ignored":
                        continue                 # you chose to skip it; stays recorded as ignored
                    have = prev is not None and status != "pending"       # downloaded or adopted
                    if have and prev["sig"] == sig:
                        unchanged += 1           # already downloaded and unchanged
                        prev.pop("update_sig", None)
                        if "section" not in prev:  # older state: remember the week for grouping
                            prev["section"] = secn
                        continue
                    size = ct.get("filesize", 0)
                    cat = None
                    if have:                     # changed on Moodle
                        dest, kind = Path(prev["path"]), "UPD"
                    else:
                        cat = classify(categories, ct.get("filename"), mod.get("name"), sec_name)
                        target = folder if cat == "." else folder / cat
                        dest, kind = target / fname, "NEW"
                    entries.append(dict(key=key, ct=ct, sig=sig, prev=prev if kind == "UPD" else None, kind=kind,
                                        folder=folder, dest=dest, cat=cat, section=secn, sec_name=sec_name,
                                        mod_name=mod.get("name") or "", size=size,
                                        first_seen=(prev or {}).get("first_seen", now)))
        # week grouping: >= threshold items of one category from one week -> '<category>/Week NN/'
        if week_rule["threshold"] > 0:
            counts = week_counts(state, c["id"], folder, week_rule["categories"])
            pend = {}
            for e in entries:
                if e["kind"] == "NEW" and e["cat"] in week_rule["categories"] and e["section"] != 0:
                    pend.setdefault((e["cat"], e["section"]), []).append(e)
            for (cat, secn), es in pend.items():
                wd = week_dir(folder, cat, secn)
                if wd.is_dir() or len(counts.get((cat, secn), [])) + len(es) >= week_rule["threshold"]:
                    for e in es:
                        e["dest"] = wd / e["dest"].name
        # record what is new / changed so the state knows ALL files Moodle has
        for e in entries:
            if e["kind"] == "NEW":
                state[e["key"]] = {"sig": e["sig"], "path": str(e["dest"]), "section": e["section"], "status": "pending",
                                   "moodle_name": e["mod_name"], "sec_name": e["sec_name"], "size": e["size"],
                                   "first_seen": e["first_seen"]}
            else:
                state[e["key"]]["update_sig"] = e["sig"]
        for k in [k for k, v in state.items() if k.startswith(f"{c['id']}:") and k not in seen and v.get("status") == "pending"]:
            del state[k]                         # removed from Moodle before you downloaded it
        if entries:
            groups.append(dict(label=c["fullname"], folder=folder, entries=entries, collapsed=False, index=index))
    return groups, adopted, unchanged, dirty, course_folders


class Picker:
    """Selection state machine (kept separate from curses so it can be tested)."""
    def __init__(self, groups):
        self.groups = groups
        self.selected = set()          # ids of chosen entries
        self.cursor = 0
        self.msg = ""
        for gi, g in enumerate(groups):
            for ei, e in enumerate(g["entries"]):
                e["id"] = (gi, ei)

    def rows(self):
        out = []
        for gi, g in enumerate(self.groups):
            out.append(("header", gi))
            if not g["collapsed"]:
                out += [("item", gi, ei) for ei in range(len(g["entries"]))]
        out.append(("action",))
        out.append(("read",))
        return out

    def toggle_group(self, gi, on=None):
        ids = {e["id"] for e in self.groups[gi]["entries"]}
        on = (not ids <= self.selected) if on is None else on
        self.selected = (self.selected | ids) if on else (self.selected - ids)

    def handle(self, key):
        rows = self.rows()
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        row = rows[self.cursor]
        self.msg = ""
        if key == "up":      self.cursor = max(0, self.cursor - 1)
        elif key == "down":  self.cursor = min(len(rows) - 1, self.cursor + 1)
        elif key == "pgup":  self.cursor = max(0, self.cursor - 10)
        elif key == "pgdn":  self.cursor = min(len(rows) - 1, self.cursor + 10)
        elif key == "home":  self.cursor = 0
        elif key == "end":   self.cursor = len(rows) - 1
        elif key in ("left", "right") and row[0] in ("header", "item"):
            gi = row[1]
            self.groups[gi]["collapsed"] = key == "left"
            if key == "left":                    # land on the header after collapsing
                self.cursor = self.rows().index(("header", gi))
        elif key == "enter":
            if row[0] == "item":
                eid = self.groups[row[1]]["entries"][row[2]]["id"]
                self.selected ^= {eid}
            elif row[0] == "header":
                self.toggle_group(row[1])
            elif row[0] == "read":
                return "read"
            else:
                if self.selected:
                    return "download"
                self.msg = "Nothing selected."
        elif key == "read":
            return "read"
        elif key == "all":
            for gi in range(len(self.groups)): self.toggle_group(gi, True)
        elif key == "none":
            self.selected = set()
        elif key == "download":
            if self.selected:
                return "download"
            self.msg = "Nothing selected."
        elif key == "quit":
            return "quit"
        return None


def list_folders(root, max_depth=3):
    """Folders under root for the folder chooser: [(path, depth, n_pdfs)]; root itself first."""
    def n_pdfs(p):
        return sum(1 for q in p.rglob("*.pdf") if VERSIONS_DIR not in q.parts and "formatted txt" not in q.parts)
    out = [(root, 0, n_pdfs(root))]

    def walk(p, depth):
        for d in sorted(x for x in p.iterdir() if x.is_dir() and not x.name.startswith((".", "_")) and x.name != "formatted txt"):
            out.append((d, depth, n_pdfs(d)))
            if depth < max_depth:
                walk(d, depth + 1)
    walk(root, 1)
    return out


def run_read(folder, read_script):
    """Run the read command (PDFs -> text files in '<folder>/formatted txt/') in the normal terminal."""
    import importlib.util
    print(f"\n== read command on: {folder}\n")
    if importlib.util.find_spec("pymupdf") is None and importlib.util.find_spec("fitz") is None:
        print("The read command needs pymupdf. Install it with:\n    python3 -m pip install pymupdf")
        return
    if not Path(read_script).exists():
        print(f"read command not found: {read_script}")
        return
    subprocess.run([sys.executable, str(read_script), str(folder)])


def run_picker(groups, root, read_script):
    """Interactive screen. Returns the chosen entries to download, or None if the user quit.
    The 'read command' action runs inside the loop and then returns here."""
    import curses

    keymap = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
              curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn", curses.KEY_HOME: "home", curses.KEY_END: "end",
              10: "enter", 13: "enter", curses.KEY_ENTER: "enter",
              ord("a"): "all", ord("n"): "none", ord("d"): "download", ord("r"): "read", ord("q"): "quit", 27: "quit"}
    pk = Picker(groups)

    def clip(text, w):
        return text if len(text) <= w else text[: max(0, w - 1)] + "…"

    def draw(scr):
        scr.erase()
        h, w = scr.getmaxyx()
        pending = sum(len(g["entries"]) for g in groups)
        title = f"Moodle sync - {pending} files pending, {len(pk.selected)} selected" if pending else "Moodle sync - nothing pending"
        scr.addstr(0, 0, clip(title, w - 1), curses.A_BOLD)
        rows = pk.rows()
        pk.cursor = max(0, min(pk.cursor, len(rows) - 1))
        body = h - 4
        top = max(0, min(pk.cursor - body // 2, len(rows) - body))
        for i, row in enumerate(rows[top: top + body]):
            y = 2 + i
            if row[0] == "header":
                g = groups[row[1]]
                n_sel = sum(1 for e in g["entries"] if e["id"] in pk.selected)
                text = f"{'▸' if g['collapsed'] else '▾'} {g['label']}  ({n_sel}/{len(g['entries'])} selected)"
                attr = curses.A_BOLD
            elif row[0] == "item":
                e = groups[row[1]]["entries"][row[2]]
                box = "[x]" if e["id"] in pk.selected else "[ ]"
                rel = e["dest"].relative_to(e["folder"])
                text = f"   {box} {e['kind']} {rel}   {human(e['size'])}  · {e['sec_name']}"
                attr = 0
            elif row[0] == "read":
                text = "   >>> Run read command on a folder…   (PDFs -> text files)"
                attr = curses.A_BOLD
            else:
                text = f"   >>> Download {len(pk.selected)} selected file(s)"
                attr = curses.A_BOLD
            if top + i == pk.cursor:
                attr |= curses.A_REVERSE
            scr.addstr(y, 0, clip(text, w - 1).ljust(w - 1) if attr & curses.A_REVERSE else clip(text, w - 1), attr)
        foot = "↑/↓ move  Enter tick/untick  ←/→ collapse/expand  a all  n none  d download  r read command  q quit"
        scr.addstr(h - 2, 0, clip(foot, w - 1))
        if pk.msg:
            scr.addstr(h - 1, 0, clip(pk.msg, w - 1), curses.A_BOLD)
        scr.refresh()

    def choose_folder(scr):
        """Sub-screen: pick any folder under the root. Returns a Path or None."""
        items, cur = list_folders(root), 0
        while True:
            scr.erase()
            h, w = scr.getmaxyx()
            scr.addstr(0, 0, clip("Run read command on which folder?  (writes 'formatted txt/' inside it)", w - 1), curses.A_BOLD)
            body = h - 4
            top = max(0, min(cur - body // 2, len(items) - body))
            for i, (p, depth, n) in enumerate(items[top: top + body]):
                name = f"{p.name}  (all modules)" if depth == 0 else p.name
                text = f"  {'   ' * depth}{name}   ({n} PDF{'s' if n != 1 else ''})"
                attr = curses.A_REVERSE if top + i == cur else 0
                scr.addstr(2 + i, 0, clip(text, w - 1).ljust(w - 1) if attr else clip(text, w - 1), attr)
            scr.addstr(h - 2, 0, clip("↑/↓ move   Enter run   Esc/q back", w - 1))
            scr.refresh()
            k = keymap.get(scr.getch())
            if k == "up": cur = max(0, cur - 1)
            elif k == "down": cur = min(len(items) - 1, cur + 1)
            elif k == "pgup": cur = max(0, cur - 10)
            elif k == "pgdn": cur = min(len(items) - 1, cur + 10)
            elif k == "enter": return items[cur][0]
            elif k == "quit": return None

    result = {}

    def loop(scr):
        curses.curs_set(0)
        scr.keypad(True)
        while True:
            draw(scr)
            k = keymap.get(scr.getch())
            if not k:
                continue
            out = pk.handle(k)
            if out == "read":
                folder = choose_folder(scr)
                if folder:
                    curses.endwin()                      # leave the full-screen UI, show normal terminal output
                    run_read(folder, read_script)
                    input("\nPress Enter to return...")
                    scr.clear()
                    scr.refresh()
            elif out:
                result["out"] = out
                return

    curses.wrapper(loop)
    if result.get("out") != "download":
        return None
    return [e for g in groups for e in g["entries"] if e["id"] in pk.selected]


def download_entries(m, entries, state, counts):
    for e in entries:
        folder, ct, prev, dest = e["folder"], e["ct"], e["prev"], e["dest"]
        index = next(g["index"] for g in e["_groups"] if g["folder"] == folder)
        if not prev:                              # pick a free name (different file, same name -> week prefix)
            fname, n = dest.name, 0
            while dest.exists():
                n += 1
                pre = f"{e['section']:02d} " if n == 1 else f"{e['section']:02d}-{n} "
                dest = dest.parent / (pre + fname)
        rel = dest.relative_to(folder)
        tmp = folder / ".moodle_download.tmp"
        try:
            m.download(ct["fileurl"], tmp)
        except Exception as ex:
            print(f"  ! {rel}: download failed ({ex})")
            continue
        if not prev:                              # confirm duplicates by content (catches small files)
            got = tmp.stat().st_size
            dup = next((p for p in index.get(got, []) if sha256(p) == sha256(tmp)), None)
            if dup:
                tmp.unlink()
                print(f"  = {rel}: identical to {dup.relative_to(folder)}, not kept (marked downloaded)")
                state[e["key"]] = {"sig": e["sig"], "path": str(dup), "adopted": True, "section": e["section"]}
                counts["same"] += 1
                continue
        if dest.exists():                         # keep the previous version rather than overwrite silently
            vdir = dest.parent / VERSIONS_DIR
            vdir.mkdir(exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(dest.stat().st_mtime))
            dest.replace(vdir / f"{dest.stem}.{stamp}{dest.suffix}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dest)
        if ct.get("timemodified"):
            os.utime(dest, (ct["timemodified"], ct["timemodified"]))
        state[e["key"]] = {"sig": e["sig"], "path": str(dest), "section": e["section"]}
        if prev and prev.get("adopted"):
            state[e["key"]]["adopted"] = True
        index.setdefault(dest.stat().st_size, []).append(dest)
        counts["upd" if prev else "new"] += 1
        print(f"  + {'updated' if prev else 'saved'}  {rel}")
        STATE_PATH.write_text(json.dumps(state, indent=1))   # save as we go: an interrupted run loses nothing


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--get-token", action="store_true", help="obtain a token via the browser login flow and save it")
    ap.add_argument("--probe", action="store_true", help="read-only check of what your Moodle token can do; writes moodle_probe_report.json")
    ap.add_argument("--list-courses", action="store_true", help="show enrolled courses and their folder match, then exit")
    ap.add_argument("--dry-run", "--list", action="store_true", help="just print the pending files; change nothing")
    ap.add_argument("--all", action="store_true", help="no picker: download everything pending (for scripts)")
    ap.add_argument("--tui", action="store_true", help="use the terminal picker instead of the browser GUI")
    ap.add_argument("--no-browser", action="store_true", help="GUI: don't open the browser automatically")
    ap.add_argument("--port", type=int, default=0, help="GUI: port to listen on (default: any free port)")
    ap.add_argument("--read", metavar="FOLDER", help="run the read command (PDFs -> text) on a folder (absolute, or relative to dest_root)")
    ap.add_argument("--course", help="only look at courses whose name contains this text")
    ap.add_argument("--create-notes", metavar="MODULE", help="generate notes with an LLM for one module folder (name, or prefix like LZSCC.323); "
                    "manual and token-guarded; with --dry-run it only prints the plan")
    ap.add_argument("--what", default="all", help="--create-notes: lectures, summaries, code, workshops (=summaries+code), guide, all; comma-separated")
    ap.add_argument("--week", type=int, help="--create-notes: only this week's lectures/workshops")
    ap.add_argument("--yes", action="store_true", help="--create-notes: skip the confirmation question")
    ap.add_argument("--force", action="store_true", help="--create-notes: regenerate up-to-date files and replace edited ones (a .bak is kept)")
    args = ap.parse_args()

    cfg = load_json(CONFIG_PATH, None)
    if not cfg:
        sys.exit(f"Missing {CONFIG_PATH.name}. Copy moodle_sync.config.example.json to {CONFIG_PATH.name} and edit it (see README).")
    if args.get_token:
        return cmd_get_token(cfg["site_url"])
    if not cfg.get("dest_root"):
        sys.exit('Set "dest_root" in moodle_sync.config.json to the folder that contains your module folders.')
    root = Path(cfg["dest_root"]).expanduser()
    if not root.is_dir():
        sys.exit(f'dest_root does not exist: {root}')
    read_script = Path(cfg.get("read_command") or HERE / "read_command.py").expanduser()
    if args.read:
        target = Path(args.read).expanduser()
        target = target if target.is_absolute() else root / target
        if not target.is_dir():
            sys.exit(f"Not a folder: {target}")
        return run_read(target, read_script)

    if args.create_notes:
        from moodle_tool import notes_cli          # needs no Moodle connection, only your local files and an LLM
        sys.exit(notes_cli.run(args.create_notes, cfg, root, HERE, what=args.what, week=args.week, yes=args.yes,
                               force=args.force, dry_run=args.dry_run))
    week_rule = {**DEFAULT_WEEK_RULE, **(cfg.get("week_folders") or {})}
    categories = {**DEFAULT_CATEGORIES, **cfg.get("keywords", {})}
    exclude = {str(c).upper() for c in cfg.get("exclude_course_ids", [])}
    m = Moodle(cfg["site_url"], get_token())

    info = m.call("core_webservice_get_site_info")
    print(f"Connected to {info.get('sitename')} as {info.get('fullname')}")
    courses = [c for c in m.call("core_enrol_get_users_courses", userid=info["userid"]) if str(c["id"]) not in exclude]
    folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]

    if args.probe:
        import moodle_probe
        return moodle_probe.run(m, courses)

    if args.list_courses:
        for c in sorted(courses, key=lambda c: c["fullname"]):
            f = match_folder(c, folders)
            print(f"[{c['id']}] {c['fullname']}  ->  {f.name if f else '(no matching folder)'}")
        return

    state = load_json(STATE_PATH, {})
    if not (args.tui or args.dry_run or args.all):
        import moodle_gui                      # the browser GUI (default)
        return moodle_gui.run(sys.modules[__name__], m, cfg, root, state, categories, week_rule, courses, folders,
                              read_script, port=args.port, open_browser=not args.no_browser)
    snapshot = json.dumps(state, sort_keys=True)
    groups, adopted, unchanged, dirty, course_folders = scan(m, courses, folders, state, categories, week_rule, args)
    for g in groups:
        for e in g["entries"]:
            e["_groups"] = groups
    moved = regroup(state, course_folders, week_rule, dry_run=args.dry_run)
    if not args.dry_run:
        write_structure_readme(root, categories, week_rule, course_folders)
    if json.dumps(state, sort_keys=True) != snapshot and not args.dry_run:
        STATE_PATH.write_text(json.dumps(state, indent=1))
    pending = sum(len(g["entries"]) for g in groups)
    print(f"{unchanged} already downloaded, {adopted} existing files recognised and marked as downloaded, {pending} pending.")

    if args.dry_run:
        for g in groups:
            print(f"\n== {g['label']}")
            for e in g["entries"]:
                print(f"   {e['kind']} {e['dest'].relative_to(e['folder'])}   {human(e['size'])}  · {e['sec_name']} / {e['mod_name']}")
        return

    if args.all:
        chosen = [e for g in groups for e in g["entries"]]
        if not chosen:
            return
    else:
        if not sys.stdin.isatty():
            if pending:
                sys.exit("Not an interactive terminal. Use --all to download everything pending, or --dry-run to list.")
            return
        chosen = run_picker(groups, root, read_script)
        if not chosen:
            print("Nothing downloaded." + (" Unselected files stay pending for next time." if pending else ""))
            return

    counts = {"new": 0, "upd": 0, "same": 0}
    print(f"\nDownloading {len(chosen)} file(s)...")
    download_entries(m, chosen, state, counts)
    regroup(state, course_folders, week_rule)
    STATE_PATH.write_text(json.dumps(state, indent=1))
    left = pending - len(chosen)
    print(f"\nDone: {counts['new']} new, {counts['upd']} updated, {counts['same']} identical to existing. {left} still pending.")


if __name__ == "__main__":
    main()
