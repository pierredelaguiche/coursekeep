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

from . import __version__, ui
from .process_lock import process_lock

HERE = Path(__file__).resolve().parent.parent
USER_HOME = Path.home() / ".config" / ("moodle-tool" if (Path.home() / ".config" / "moodle-tool").is_dir() and not (Path.home() / ".config" / "coursekeep").exists() else "coursekeep")
SOURCE_HOME = HERE if (HERE / "pyproject.toml").exists() else USER_HOME
TOOL_HOME = Path(os.environ.get("COURSEKEEP_HOME") or os.environ.get("MOODLE_TOOL_HOME") or SOURCE_HOME).expanduser()
CONFIG_PATH = TOOL_HOME / "coursekeep.config.json"
TOKEN_PATH = TOOL_HOME / ".coursekeep_token"
STATE_PATH = TOOL_HOME / ".coursekeep_state.json"
REPORT_PATH = TOOL_HOME / "coursekeep_probe_report.json"
OLD_NAMES = {"moodle_sync.config.json": CONFIG_PATH, ".moodle_token": TOKEN_PATH, ".moodle_sync_state.json": STATE_PATH,
             "moodle_probe_report.json": REPORT_PATH}


def migrate_names(home=None):
    home = Path(home) if home else TOOL_HOME
    for old, new in OLD_NAMES.items():
        src, dst = home / old, home / new.name
        if src.is_file() and not dst.exists():
            os.replace(src, dst)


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
NUMBERED_LECTURE = re.compile(r"^\d{1,2}\s")
DEFAULT_WEEK_RULE = {"threshold": 3, "categories": ["Workshops", "Lectures"]}
ADOPT_MIN_SIZE = 10_000
VERSIONS_DIR = "_old_versions"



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
    sys.exit("Not signed in to Moodle yet. Run: coursekeep login")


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

    idx = {}
    if folder.exists():
        for p in folder.rglob("*"):
            rel = p.relative_to(folder).parts
            if p.is_file() and not any(x.startswith((".", "_")) for x in rel):
                idx.setdefault(p.stat().st_size, []).append(p)
    return idx


def match_folder(course, folders):

    text = f"{course.get('shortname','')} {course.get('fullname','')}"
    codes = re.findall(r"[A-Z]{3,5}\.?\d{3}", text.upper())
    for code in codes:
        norm = code.replace(".", "")
        for f in folders:
            if f.name.upper().replace(".", "").startswith(norm):
                return f
    return None


def clipboard_copy(text):
    candidates = []
    if sys.platform == "darwin":
        candidates = [["pbcopy"]]
    elif os.name == "nt":
        candidates = [["clip"]]
    else:
        candidates = [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    for command in candidates:
        try:
            subprocess.run(command, input=text, text=True, check=True)
            return True
        except (FileNotFoundError, subprocess.CalledProcessError):
            pass
    return False


def cmd_get_token(base, copy_link=False):
    import base64, hashlib, secrets
    base = base.rstrip("/")
    passport = secrets.token_hex(6)
    url = f"{base}/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport={passport}"
    print("1. Open this link in your browser (logged in to Moodle):\n\n   " + url + "\n")
    if copy_link:
        if clipboard_copy(url):
            print("The sign-in link was copied to the clipboard.\n")
        else:
            print("Clipboard copy is unavailable; copy the link above manually.\n")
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
        ui.warn("Handshake check did not match (the link may be from an earlier attempt). Trying the token anyway.")
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKEN_PATH.with_name(TOKEN_PATH.name + ".tmp")
    tmp.write_text(parts[1] + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, TOKEN_PATH)
    ui.ok("Signed in. Your token is saved privately.")


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_PATH)
    try:
        os.chmod(STATE_PATH, 0o600)
    except OSError:
        pass


def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def week_counts(state, course_id, folder, cats):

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

    base = folder / cat
    if base.is_dir():
        for d in sorted(base.iterdir()):
            m_ = WEEK_DIR.match(d.name)
            if d.is_dir() and m_ and int(m_.group(1)) == section:
                return d
    return base / f"Week {section:02d}"


README_MARK = "<!-- generated by coursekeep: delete this line if you want to edit this file yourself -->"
OLD_MARKS = (README_MARK, "<!-- generated by moodle-tool: delete this line if you want to edit this file yourself -->")


def write_structure_readme(root, categories, week_rule, course_folders):
    path = root / "README.md"
    if path.exists() and not any(m in path.read_text(encoding="utf-8", errors="ignore") for m in OLD_MARKS):
        return False
    cats = "\n".join(f"- `{c if c != '.' else '(module folder itself)'}`: files whose name or activity mentions "
                     f"{', '.join(repr(k) for k in kws[:6])}" for c, kws in categories.items())
    wk = ", ".join(week_rule["categories"])
    mods = "\n".join(f"- `{p.name}`" for p in sorted(set(course_folders.values()), key=lambda p: p.name)) or "- (none yet)"
    text = f"""{README_MARK}
# {path.parent.name} folder structure

Filled by `coursekeep` from Moodle. Only this top-level README exists; the folders below do not carry their own.

```
{path.parent.name}/
  <module code and name>/          one folder per module (matched to Moodle by module code)
    <Category>/                    Lectures, Workshops, Coursework, Exams, ...
      Week NN/                     appears once {week_rule['threshold']}+ files of one week land in {wk}
        file.pdf
    _old_versions/                 earlier copies kept when Moodle updates a file
```

## Categories
{cats}
- `{FALLBACK}`: anything that matches none of the above

## Rules
- Before a Moodle file counts as new, the whole module folder is searched for a copy (same name, or same size).
  A copy anywhere in the module folder is marked downloaded and is never downloaded again.
- Files you move to another folder inside the module are followed; they are not downloaded again.
- Files you added yourself are never touched.
- Week folders use Moodle's section number. An existing folder such as `Week 1` or `week_01` is reused.

## Modules found
{mods}
"""
    path.write_text(text, encoding="utf-8")
    return True


def regroup(state, course_folders, rule, dry_run=False):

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
                if p.parent != folder / cat or not p.exists():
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
            ui.say(ui.paint("  ↪ followed", "dim") + f"  {old.name}  ->  {hit.parent.name}/{hit.name}")
            v["path"] = str(hit)
            claimed.add(str(hit))


def scan(m, courses, folders, state, categories, week_rule, args):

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
            ui.say(ui.paint("!", "yellow", "bold") + f" could not read {c['fullname']}: {e}")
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

                    key = f"{c['id']}:{mod.get('id')}:{ct.get('filepath', '/')}{ct['filename']}"
                    seen.add(key)
                    sig = [ct.get("timemodified", 0), ct.get("filesize", 0)]
                    prev = state.get(key)
                    status = (prev or {}).get("status")
                    if status in ("ignored", "pending") or prev is None:
                        hit = find_duplicate(index, claimed, fname, ct.get("filesize", 0))
                        if hit:
                            claimed.add(str(hit))
                            state[key] = {"sig": sig, "path": str(hit), "adopted": True, "section": secn,
                                          "moodle_name": mod.get("name") or "", "sec_name": sec_name, "size": ct.get("filesize", 0)}
                            adopted += 1
                            continue
                    if status == "ignored":
                        continue
                    have = prev is not None and status != "pending"
                    if have and prev["sig"] == sig:
                        unchanged += 1
                        prev.pop("update_sig", None)
                        if "section" not in prev:
                            prev["section"] = secn
                        continue
                    size = ct.get("filesize", 0)
                    cat = None
                    if have:
                        dest, kind = Path(prev["path"]), "UPD"
                    else:
                        cat = classify(categories, ct.get("filename"), mod.get("name"), sec_name)
                        target = folder if cat == "." else folder / cat
                        dest, kind = target / fname, "NEW"
                    entries.append(dict(key=key, ct=ct, sig=sig, prev=prev if kind == "UPD" else None, kind=kind,
                                        folder=folder, dest=dest, cat=cat, section=secn, sec_name=sec_name,
                                        mod_name=mod.get("name") or "", size=size,
                                        first_seen=(prev or {}).get("first_seen", now)))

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

        for e in entries:
            if e["kind"] == "NEW":
                state[e["key"]] = {"sig": e["sig"], "path": str(e["dest"]), "section": e["section"], "status": "pending",
                                   "moodle_name": e["mod_name"], "sec_name": e["sec_name"], "size": e["size"],
                                   "first_seen": e["first_seen"]}
            else:
                state[e["key"]]["update_sig"] = e["sig"]
        for k in [k for k, v in state.items() if k.startswith(f"{c['id']}:") and k not in seen and v.get("status") == "pending"]:
            del state[k]
        if entries:
            groups.append(dict(label=c["fullname"], folder=folder, entries=entries, collapsed=False, index=index))
    return groups, adopted, unchanged, dirty, course_folders


class Picker:

    def __init__(self, groups):
        self.groups = groups
        self.selected = set()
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
            if key == "left":
                self.cursor = self.rows().index(("header", gi))
        elif key == "enter":
            if row[0] == "item":
                eid = self.groups[row[1]]["entries"][row[2]]["id"]
                self.selected ^= {eid}
            elif row[0] == "header":
                self.toggle_group(row[1])
            else:
                if self.selected:
                    return "download"
                self.msg = "Nothing selected."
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


def run_picker(groups):

    import curses

    keymap = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
              curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn", curses.KEY_HOME: "home", curses.KEY_END: "end",
              10: "enter", 13: "enter", curses.KEY_ENTER: "enter",
              ord("a"): "all", ord("n"): "none", ord("d"): "download", ord("q"): "quit", 27: "quit"}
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
            else:
                text = f"   >>> Download {len(pk.selected)} selected file(s)"
                attr = curses.A_BOLD
            if top + i == pk.cursor:
                attr |= curses.A_REVERSE
            scr.addstr(y, 0, clip(text, w - 1).ljust(w - 1) if attr & curses.A_REVERSE else clip(text, w - 1), attr)
        foot = "↑/↓ move  Enter tick/untick  ←/→ collapse/expand  a all  n none  d download  q quit"
        scr.addstr(h - 2, 0, clip(foot, w - 1))
        if pk.msg:
            scr.addstr(h - 1, 0, clip(pk.msg, w - 1), curses.A_BOLD)
        scr.refresh()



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
            if out:
                result["out"] = out
                return

    curses.wrapper(loop)
    if result.get("out") != "download":
        return None
    return [e for g in groups for e in g["entries"] if e["id"] in pk.selected]


def download_entries(m, entries, state, counts):
    bar = ui.Progress(len(entries))
    for e in entries:
        bar.start(e["dest"].name)
        with process_lock(TOOL_HOME, timeout=120):
            _download_one(m, e, state, counts, bar.line)
        bar.step()
    bar.close()


def _download_one(m, e, state, counts, say=print):
    folder, ct, prev, dest = e["folder"], e["ct"], e["prev"], e["dest"]
    index = next(g["index"] for g in e["_groups"] if g["folder"] == folder)
    if not prev:
        fname, n = dest.name, 0
        while dest.exists():
            n += 1
            pre = f"{e['section']:02d} " if n == 1 else f"{e['section']:02d}-{n} "
            dest = dest.parent / (pre + fname)
    rel = dest.relative_to(folder)
    tmp = folder / f".coursekeep_download.{os.getpid()}.tmp"
    try:
        m.download(ct["fileurl"], tmp)
    except Exception as ex:
        tmp.unlink(missing_ok=True)
        say(ui.paint("  ✗ failed ", "red") + f" {rel} ({ex})")
        return
    if not prev:
        got = tmp.stat().st_size
        dup = next((p for p in index.get(got, []) if sha256(p) == sha256(tmp)), None)
        if dup:
            tmp.unlink()
            say(ui.paint("  = same   ", "dim") + f" {rel}  (already have {dup.relative_to(folder)})")
            state[e["key"]] = {"sig": e["sig"], "path": str(dup), "adopted": True, "section": e["section"]}
            counts["same"] += 1
            save_state(state)
            return
    if dest.exists():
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
    say(ui.paint("  ↻ updated" if prev else "  + saved  ", "cyan" if prev else "green") + f" {rel}")
    save_state(state)



def course_rows(state, course_folders, groups):
    waiting = {str(g["folder"]): len(g["entries"]) for g in groups}
    rows = []
    for cid, folder in sorted(course_folders.items(), key=lambda kv: kv[1].name):
        have = sum(1 for k, v in state.items() if k.startswith(cid + ":") and v.get("path")
                   and v.get("status") not in ("pending", "ignored"))
        rows.append((folder.name, have, waiting.get(str(folder), 0)))
    return rows


DEFAULT_SITE = "https://modules.lancaster.ac.uk"


def save_config(cfg):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


def base_config():
    return load_json(CONFIG_PATH, None) or {"site_url": DEFAULT_SITE, "dest_root": "", "exclude_course_ids": [],
                                           "keywords": {}, "week_folders": dict(DEFAULT_WEEK_RULE)}


def ask(question, default=""):
    hint = f" [{default}]" if default else ""
    try:
        answer = input(f"{ui.paint('?', 'cyan', 'bold')} {question}{ui.paint(hint, 'dim')}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def confirm(question, default=True):
    answer = ask(question + (" (Y/n)" if default else " (y/N)")).lower()
    return default if not answer else answer.startswith("y")


def module_folders(root):
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def set_folder(cfg, raw, interactive):
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        if not interactive or not confirm(f"{root} does not exist. Create it?"):
            sys.exit(f"No such folder: {root}")
        root.mkdir(parents=True)
    cfg["dest_root"] = str(root)
    save_config(cfg)
    ui.ok(f"Download folder: {root}")
    found = module_folders(root)
    coded = [n for n in found if re.match(r"[A-Za-z]{3,5}\.?\d{3}", n)]
    if coded:
        ui.note(f"  {len(coded)} module folder{'s' if len(coded) != 1 else ''}: " + ", ".join(coded[:6]) + (" …" if len(coded) > 6 else ""))
    else:
        ui.warn("No module folders yet. Make one per module, named with its code first, e.g. 'LZSCC.323 Deep Learning'.")
    return root


def set_site(cfg, raw):
    url = raw.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    cfg["site_url"] = url
    save_config(cfg)
    ui.ok(f"Moodle: {url}")


def show_config(cfg):
    token = bool(os.environ.get("MOODLE_TOKEN") or TOKEN_PATH.exists())
    rows = [("Moodle", cfg.get("site_url") or ui.paint("not set", "yellow")),
            ("Download folder", cfg.get("dest_root") or ui.paint("not set", "yellow")),
            ("Signed in", "yes" if token else ui.paint("no", "yellow")),
            ("Settings file", str(CONFIG_PATH))]
    for label, value in rows:
        print(f"  {ui.paint(label.ljust(16), 'dim')}{value}")


def cmd_setup(cfg, copy_link=False):
    print(ui.paint("Set up coursekeep", "bold") + ui.paint("  (Enter keeps the value in brackets)", "dim"))
    set_site(cfg, ask("Moodle address", cfg.get("site_url") or DEFAULT_SITE))
    folder = ask("Download folder (holds one folder per module)", cfg.get("dest_root") or "~/Documents/Uni")
    set_folder(cfg, folder, interactive=True)
    signed_in = bool(os.environ.get("MOODLE_TOKEN") or TOKEN_PATH.exists())
    if not signed_in or confirm("Sign in to Moodle again?", default=False):
        print()
        cmd_get_token(cfg["site_url"], copy_link=copy_link)
    print()
    ui.ok("Ready. Run coursekeep to pick files.")


def main():
    ap = argparse.ArgumentParser(prog="coursekeep", description="Check Moodle and download the course files you pick.",
                                 epilog="commands: setup (guided first run), login (sign in to Moodle), config (show settings)")
    ap.add_argument("command", nargs="?", choices=["setup", "login", "config"], help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version=f"coursekeep {__version__}")
    ap.add_argument("--folder", metavar="PATH", help="set the download folder (the one holding your module folders)")
    ap.add_argument("--site", metavar="URL", help="set the Moodle address")
    ap.add_argument("--get-token", action="store_true", help="obtain a token via the browser login flow and save it")
    ap.add_argument("--copy", action="store_true", help="copy the sign-in link to the clipboard when supported")
    ap.add_argument("--probe", action="store_true", help="read-only check of what your Moodle token can do; writes coursekeep_probe_report.json")
    ap.add_argument("--list-courses", action="store_true", help="show enrolled courses and their folder match, then exit")
    ap.add_argument("--dry-run", "--list", action="store_true", help="just print the pending files; change nothing")
    ap.add_argument("--all", action="store_true", help="no picker: download everything pending (for scripts)")
    ap.add_argument("--course", help="only look at courses whose name contains this text")
    args = ap.parse_args()
    migrate_names()

    interactive = sys.stdin.isatty()
    cfg = base_config()
    if args.command == "setup":
        return cmd_setup(cfg, copy_link=args.copy)
    if args.site:
        set_site(cfg, args.site)
    if args.folder:
        set_folder(cfg, args.folder, interactive)
    if args.command == "config":
        return show_config(cfg)
    if args.command == "login" or args.get_token:
        return cmd_get_token(cfg["site_url"], copy_link=args.copy)
    if args.site or args.folder:
        return
    ready = cfg.get("dest_root") and Path(cfg["dest_root"]).expanduser().is_dir() and (os.environ.get("MOODLE_TOKEN") or TOKEN_PATH.exists())
    if not ready:
        if not interactive:
            sys.exit("coursekeep is not set up yet. Run: coursekeep setup")
        cmd_setup(cfg, copy_link=args.copy)
        print()
    root = Path(cfg["dest_root"]).expanduser()
    week_rule = {**DEFAULT_WEEK_RULE, **(cfg.get("week_folders") or {})}
    categories = {**DEFAULT_CATEGORIES, **cfg.get("keywords", {})}
    exclude = {str(c).upper() for c in cfg.get("exclude_course_ids", [])}
    m = Moodle(cfg["site_url"], get_token())

    ui.intro(__version__)
    with ui.Spinner("Connecting to Moodle…"):
        info = m.call("core_webservice_get_site_info")
        courses = [c for c in m.call("core_enrol_get_users_courses", userid=info["userid"]) if str(c["id"]) not in exclude]
    ui.ok(f"{info.get('sitename')} · {info.get('fullname')}")
    folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]

    if args.probe:
        from . import probe
        probe.REPORT = REPORT_PATH
        return probe.run(m, courses)

    if args.list_courses:
        for c in sorted(courses, key=lambda c: c["fullname"]):
            f = match_folder(c, folders)
            print(f"  {ui.paint(str(c['id']).rjust(6), 'dim')}  {c['fullname']}  {ui.paint('→', 'dim')}  {f.name if f else ui.paint('no matching folder', 'yellow')}")
        return

    state = load_json(STATE_PATH, {})
    snapshot = json.dumps(state, sort_keys=True)
    with ui.Spinner("Reading courses…"):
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
    ui.chart(course_rows(state, course_folders, groups))
    parts = [f"{n} {what}" for n, what in ((adopted, "recognised on disk"), (pending, "to download")) if n]
    ui.note(" · ".join(parts) if parts else "Everything is up to date.")

    if args.dry_run:
        for g in groups:
            print("\n" + ui.paint(g["label"], "bold"))
            for e in g["entries"]:
                tag = ui.paint("upd", "cyan") if e["kind"] == "UPD" else ui.paint("new", "green")
                print(f"  {tag}  {e['dest'].relative_to(e['folder'])}  {ui.paint(human(e['size']) + '  ' + e['sec_name'], 'dim')}")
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
        chosen = run_picker(groups)
        if not chosen:
            ui.note("Nothing downloaded." + (" Unselected files stay pending." if pending else ""))
            return

    counts = {"new": 0, "upd": 0, "same": 0}
    download_entries(m, chosen, state, counts)
    regroup(state, course_folders, week_rule)
    STATE_PATH.write_text(json.dumps(state, indent=1))
    left = pending - len(chosen)
    ui.ok(f"{counts['new']} saved · {counts['upd']} updated · {counts['same']} already had" + (f" · {left} still pending" if left else ""))

