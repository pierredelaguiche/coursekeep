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


# ---------- scan / pick / download ----------
def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def scan(m, courses, root, folders, state, categories, args):
    """Compare Moodle with local state. Returns (groups, adopted_count, unchanged_count).
    Files you already have are adopted into `state` (marked downloaded); everything else
    new or changed becomes a pending entry. Nothing is downloaded here."""
    groups, adopted, unchanged = [], 0, 0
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
        index = build_index(folder)
        planned = set()
        entries = []
        for sec in sections:
            sec_name = sec.get("name") or ""
            for mod in sec.get("modules", []):
                for ct in mod.get("contents", []) or []:
                    if ct.get("type") != "file" or not ct.get("fileurl"):
                        continue
                    fname = safe(ct["filename"])
                    # stable key: survives Moodle bumping the file revision number in its URL
                    key = f"{c['id']}:{mod.get('id')}:{ct.get('filepath', '/')}{ct['filename']}"
                    sig = [ct.get("timemodified", 0), ct.get("filesize", 0)]
                    prev = state.get(key)
                    if prev and prev["sig"] == sig:
                        unchanged += 1           # already downloaded and unchanged
                        continue
                    size = ct.get("filesize", 0)
                    if prev:                     # changed on Moodle
                        dest, kind = Path(prev["path"]), "UPD"
                    else:
                        cands = index.get(size, []) if size else []
                        same_name = [p for p in cands if _norm(p.stem) == _norm(Path(fname).stem)]
                        hit = same_name[0] if same_name else (cands[0] if cands and size >= ADOPT_MIN_SIZE else None)
                        if hit:                  # you already have it -> mark as downloaded
                            state[key] = {"sig": sig, "path": str(hit)}
                            adopted += 1
                            continue
                        cat = classify(categories, ct.get("filename"), mod.get("name"), sec_name)
                        target = folder if cat == "." else folder / cat
                        dest, kind = target / fname, "NEW"
                    entries.append(dict(key=key, ct=ct, sig=sig, prev=prev, kind=kind, folder=folder, dest=dest,
                                        section=sec.get("section", 0), sec_name=sec_name, mod_name=mod.get("name") or "",
                                        size=size))
        if entries:
            groups.append(dict(label=c["fullname"], folder=folder, entries=entries, collapsed=False, index=index))
    return groups, adopted, unchanged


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
        elif key in ("left", "right") and row[0] != "action":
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
    """Interactive list. Returns the chosen entries, or None if the user quit."""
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
        scr.addstr(0, 0, clip(f"Moodle sync - {pending} files pending, {len(pk.selected)} selected", w - 1), curses.A_BOLD)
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
        foot = "↑/↓ move   Enter tick/untick (on a course: whole course)   ←/→ collapse/expand   a all   n none   d download   q quit"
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
            if k:
                out = pk.handle(k)
                if out:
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
                state[e["key"]] = {"sig": e["sig"], "path": str(dup)}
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
        state[e["key"]] = {"sig": e["sig"], "path": str(dest)}
        index.setdefault(dest.stat().st_size, []).append(dest)
        counts["upd" if prev else "new"] += 1
        print(f"  + {'updated' if prev else 'saved'}  {rel}")
        STATE_PATH.write_text(json.dumps(state, indent=1))   # save as we go: an interrupted run loses nothing


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--get-token", action="store_true", help="obtain a token via the browser login flow and save it")
    ap.add_argument("--list-courses", action="store_true", help="show enrolled courses and their folder match, then exit")
    ap.add_argument("--dry-run", "--list", action="store_true", help="just print the pending files; change nothing")
    ap.add_argument("--all", action="store_true", help="no picker: download everything pending (for scripts)")
    ap.add_argument("--course", help="only look at courses whose name contains this text")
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
    categories = {**DEFAULT_CATEGORIES, **cfg.get("keywords", {})}
    exclude = {str(c).upper() for c in cfg.get("exclude_course_ids", [])}
    m = Moodle(cfg["site_url"], get_token())

    info = m.call("core_webservice_get_site_info")
    print(f"Connected to {info.get('sitename')} as {info.get('fullname')}")
    courses = [c for c in m.call("core_enrol_get_users_courses", userid=info["userid"]) if str(c["id"]) not in exclude]
    folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]

    if args.list_courses:
        for c in sorted(courses, key=lambda c: c["fullname"]):
            f = match_folder(c, folders)
            print(f"[{c['id']}] {c['fullname']}  ->  {f.name if f else '(no matching folder)'}")
        return

    state = load_json(STATE_PATH, {})
    groups, adopted, unchanged = scan(m, courses, root, folders, state, categories, args)
    for g in groups:
        for e in g["entries"]:
            e["_groups"] = groups
    if adopted and not args.dry_run:
        STATE_PATH.write_text(json.dumps(state, indent=1))
    pending = sum(len(g["entries"]) for g in groups)
    print(f"{unchanged} already downloaded, {adopted} existing files recognised and marked as downloaded, {pending} pending.")
    if not pending:
        return

    if args.dry_run:
        for g in groups:
            print(f"\n== {g['label']}")
            for e in g["entries"]:
                print(f"   {e['kind']} {e['dest'].relative_to(e['folder'])}   {human(e['size'])}  · {e['sec_name']} / {e['mod_name']}")
        return

    if args.all:
        chosen = [e for g in groups for e in g["entries"]]
    else:
        if not sys.stdin.isatty():
            sys.exit("Not an interactive terminal. Use --all to download everything pending, or --dry-run to list.")
        chosen = run_picker(groups)
        if not chosen:
            print("Nothing downloaded. Unselected files stay pending for next time.")
            return

    counts = {"new": 0, "upd": 0, "same": 0}
    print(f"\nDownloading {len(chosen)} file(s)...")
    download_entries(m, chosen, state, counts)
    STATE_PATH.write_text(json.dumps(state, indent=1))
    left = pending - len(chosen)
    print(f"\nDone: {counts['new']} new, {counts['upd']} updated, {counts['same']} identical to existing. {left} still pending.")


if __name__ == "__main__":
    main()
