#!/usr/bin/env python3
"""
moodle_gui.py - local browser GUI for moodle-tool (standard library only).

Started by `python3 moodle_sync.py`. It serves one page on 127.0.0.1 showing the whole dest_root tree:
files you have, local-only files, ignored files, and new Moodle files in the folders they will go to.
Actions: download ticked files, ignore / un-ignore, run the read command on a folder, move a file to the Trash.

Safety: listens on localhost only; every API call needs a random per-run token; every path is checked to
lie inside dest_root; deleting only ever moves ONE regular file to the Trash and only after the page's confirm box.
"""
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
HIDE_DEFAULT = ["_moodle_sync", "__pycache__", "node_modules"]


class Job:
    def __init__(self, name):
        self.name, self.log, self.running, self.error, self.id = name, [], True, None, secrets.token_hex(4)

    def write(self, text):                       # used as a stdout replacement while the job runs
        for line in str(text).splitlines():
            if line.strip():
                self.log.append(line.rstrip())
        return len(text)

    def flush(self):
        pass


def move_to_trash(p: Path):
    """Move one file to the Trash (Finder on macOS, so 'Put Back' works). Returns a description."""
    if sys.platform == "darwin":
        script = 'tell application "Finder" to delete (POSIX file %s)' % json.dumps(str(p), ensure_ascii=False)
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and not p.exists():
            return "the Trash"
        err = (r.stderr or "").strip()
        trash = Path.home() / ".Trash"
    else:
        err = ""
        trash = Path.home() / ".local" / "share" / "Trash" / "files"
    try:
        trash.mkdir(parents=True, exist_ok=True)
        dest, n = trash / p.name, 0
        while dest.exists():
            n += 1
            dest = trash / f"{p.stem} {n}{p.suffix}"
        shutil.move(str(p), str(dest))
        return str(trash)
    except Exception as e:
        raise RuntimeError(f"could not move to Trash ({err or e}). Nothing was deleted.")


class App:
    def __init__(self, core, m, cfg, root, state, categories, week_rule, courses, folders, read_script):
        self.core, self.m, self.root, self.state = core, m, root, state
        self.categories, self.week_rule, self.courses, self.folders = categories, week_rule, courses, folders
        self.read_script = Path(read_script)
        self.hide = set(cfg.get("tree_hide", HIDE_DEFAULT))
        self.lock = threading.RLock()
        self.job = None
        self.entries, self.groups, self.course_folders = {}, [], {}
        self.scanned_at, self.scan_error = None, None
        self.token = secrets.token_urlsafe(24)
        self.args = type("A", (), {"course": None})()

    # ---------- Moodle scan ----------
    def refresh(self):
        with self.lock:
            try:
                snapshot = json.dumps(self.state, sort_keys=True)
                self.folders = [p for p in self.root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]
                groups, adopted, unchanged, _d, cf = self.core.scan(
                    self.m, self.courses, self.folders, self.state, self.categories, self.week_rule, self.args)
                for g in groups:
                    for e in g["entries"]:
                        e["_groups"] = groups
                self.groups, self.course_folders = groups, cf
                self.entries = {e["key"]: e for g in groups for e in g["entries"]}
                moved = self.core.regroup(self.state, cf, self.week_rule)
                try:
                    self.core.write_structure_readme(self.root, self.categories, self.week_rule, cf)
                except OSError:
                    pass
                if json.dumps(self.state, sort_keys=True) != snapshot:
                    self.core.save_state(self.state)
                self.scanned_at, self.scan_error = time.time(), None
                pend = sum(1 for e in self.entries.values() if e["kind"] == "NEW")
                print(f"Checked Moodle: {unchanged} downloaded, {adopted} existing files matched, {pend} new, "
                      f"{len(self.entries) - pend} updated" + (f", {moved} regrouped." if moved else "."))
            except Exception as e:                # network down, token expired, ...
                self.scan_error = str(e)
                print(f"! Moodle check failed: {e}")

    # ---------- tree ----------
    def tree(self):
        with self.lock:
            root, st = self.root, self.state
            real = {}
            for k, v in st.items():
                if v.get("status") not in ("pending", "ignored"):
                    real.setdefault(v["path"], (k, v))
            top = {"name": root.name, "rel": "", "type": "dir", "virtual": False, "kids": {}}

            def ensure(parts, virtual=False):
                node = top
                for i, part in enumerate(parts):
                    kid = node["kids"].get(part)
                    if kid is None:
                        kid = {"name": part, "rel": "/".join(parts[: i + 1]), "type": "dir", "virtual": virtual, "kids": {}}
                        node["kids"][part] = kid
                    node = kid
                return node

            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in self.hide)
                rel = Path(dirpath).relative_to(root)
                node = ensure(rel.parts)
                for fn in sorted(filenames):
                    if fn.startswith(".") or fn in self.hide:
                        continue
                    p = Path(dirpath) / fn
                    try:
                        stt = p.stat()
                    except OSError:
                        continue
                    parts = rel.parts + (fn,)
                    n = {"name": fn, "rel": "/".join(parts), "type": "file", "size": stt.st_size,
                         "ts": getattr(stt, "st_birthtime", stt.st_mtime), "mtime": stt.st_mtime}
                    hit = real.get(str(p))
                    if hit:
                        k, v = hit
                        n.update(status="update" if v.get("update_sig") else ("adopted" if v.get("adopted") else "downloaded"),
                                 key=k, moodle=v.get("moodle_name", ""), week=v.get("sec_name", ""))
                    elif "_old_versions" in parts:
                        n["status"] = "archived"
                    elif "formatted txt" in parts or (len(parts) == 1 and fn == "README.md" and self._generated_readme(p)):
                        n["status"] = "generated"
                    else:
                        n["status"] = "local"
                    node["kids"][fn] = n
            # records for Moodle files that are not (yet) on disk
            for k, v in st.items():
                s = v.get("status")
                try:
                    parts = Path(v["path"]).relative_to(root).parts
                except ValueError:
                    continue
                if s in ("pending", "ignored"):
                    status = "new" if s == "pending" else "ignored"
                elif not Path(v["path"]).exists():
                    status = "missing"
                else:
                    continue
                parent = ensure(parts[:-1], virtual=True)
                name = parts[-1]
                key = name if name not in parent["kids"] else f"{name}\0{status}"
                parent["kids"][key] = {"name": name, "rel": "/".join(parts), "type": "file", "status": status, "key": k,
                                       "size": v.get("size", 0), "moodle": v.get("moodle_name", ""),
                                       "week": v.get("sec_name", ""), "first_seen": v.get("first_seen")}

            totals = {"new": 0, "update": 0, "local": 0, "ignored": 0, "missing": 0, "downloaded": 0}

            def finish(node):
                kids = list(node["kids"].values()) if node["type"] == "dir" else []
                for kid in kids:
                    if kid["type"] == "dir":
                        finish(kid)
                    else:
                        t = {"adopted": "downloaded"}.get(kid["status"], kid["status"])
                        if t in totals:
                            totals[t] += 1
                node["kids"] = sorted(kids, key=lambda x: (x["type"] != "dir", x["name"].lower()))

            finish(top)
            return {"root": top, "totals": totals, "scanned_at": self.scanned_at, "scan_error": self.scan_error,
                    "read_ready": self._read_ready()}

    def _generated_readme(self, p):
        try:
            return self.core.README_MARK in p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False

    def _read_ready(self):
        import importlib.util
        return self.read_script.exists() and (importlib.util.find_spec("pymupdf") is not None or importlib.util.find_spec("fitz") is not None)

    # ---------- actions ----------
    def safe_path(self, rel):
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError("path is outside the Y3 folder")
        return p

    def start(self, name, fn):
        with self.lock:
            if self.job and self.job.running:
                raise RuntimeError("another action is still running")
            job = self.job = Job(name)

        def run():
            try:
                with contextlib.redirect_stdout(job):
                    fn()
            except Exception as e:
                job.error = str(e)
                job.log.append(f"! {e}")
            finally:
                job.running = False

        threading.Thread(target=run, daemon=True).start()
        return job

    def download(self, keys):
        def work():
            with self.lock:
                chosen = [self.entries[k] for k in keys if k in self.entries and self.state.get(k, {}).get("status") != "ignored"]
                if not chosen:
                    print("Nothing to download.")
                    return
                counts = {"new": 0, "upd": 0, "same": 0}
                print(f"Downloading {len(chosen)} file(s)...")
                self.core.download_entries(self.m, chosen, self.state, counts)
                self.core.regroup(self.state, self.course_folders, self.week_rule)
                self.core.save_state(self.state)
                print(f"Done: {counts['new']} new, {counts['upd']} updated, {counts['same']} identical to existing.")
            print("Re-checking Moodle to update the record...")
            self.refresh()
        return self.start("download", work)

    def ignore(self, keys):
        with self.lock:
            n = 0
            for k in keys:
                v = self.state.get(k)
                if v and v.get("status") == "pending":
                    v["status"] = "ignored"
                    self.entries.pop(k, None)
                    n += 1
            self.core.save_state(self.state)
        return n

    def close_missing(self, keys):
        """Accept that you deleted these files yourself: they stop showing as missing and are not offered again
        (recorded as ignored, so Un-ignore brings them back). Only files that really are gone are closed."""
        with self.lock:
            n = 0
            for k in keys:
                v = self.state.get(k)
                if v and v.get("status") not in ("pending", "ignored") and v.get("path") and not Path(v["path"]).exists():
                    v["status"] = "ignored"
                    v.pop("update_sig", None)
                    n += 1
            if n:
                self.core.save_state(self.state)
        return n

    def unignore(self, keys):
        with self.lock:
            for k in keys:
                if self.state.get(k, {}).get("status") == "ignored":
                    del self.state[k]
            self.core.save_state(self.state)
        return self.start("refresh", self.refresh)

    def redownload(self, key):
        with self.lock:
            v = self.state.get(key)
            if not v or v.get("status") in ("pending", "ignored"):
                raise ValueError("unknown file")
            del self.state[key]
            self.core.save_state(self.state)
        return self.start("refresh", self.refresh)

    def read(self, rel):
        folder = self.safe_path(rel)
        if not folder.is_dir():
            raise ValueError("not a folder")

        def work():
            if not self._read_ready():
                print("The read command needs pymupdf. Install it with:  python3 -m pip install pymupdf")
                return
            print(f"Read command on: {folder}")
            proc = subprocess.Popen([sys.executable, str(self.read_script), str(folder)], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            for line in proc.stdout:
                print(line.rstrip())
            proc.wait()
            print("Finished." if proc.returncode == 0 else f"Read command exited with code {proc.returncode}.")
        return self.start("read", work)

    def delete(self, rel):
        p = self.safe_path(rel)
        if p.is_symlink() or not p.is_file():
            raise ValueError("only regular files can be deleted")
        where = move_to_trash(p)
        return where


class Handler(BaseHTTPRequestHandler):
    app = None
    port = 0

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def do_GET(self):
        u = urlparse(self.path)
        if not self._host_ok():
            return self._send(403, b"bad host", "text/plain")
        if u.path == "/":
            if parse_qs(u.query).get("t", [""])[0] != self.app.token:
                return self._send(403, b"Open the link printed in the terminal (it contains a one-time token).", "text/plain")
            return self._send(200, (HERE / "gui.html").read_bytes(), "text/html; charset=utf-8")
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        a = self.app
        if u.path == "/api/tree":
            return self._send(200, a.tree())
        if u.path == "/api/job":
            j = a.job
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            if not j:
                return self._send(200, {"id": None, "running": False, "lines": [], "next": 0})
            return self._send(200, {"id": j.id, "name": j.name, "running": j.running, "error": j.error,
                                    "lines": j.log[since:], "next": len(j.log)})
        self._send(404, {"error": "not found"})

    def _authed(self):
        return self._host_ok() and secrets.compare_digest(self.headers.get("X-Token", ""), self.app.token)

    def do_POST(self):
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(min(n, 1_000_000)) or b"{}")
            a, path = self.app, urlparse(self.path).path
            if path == "/api/refresh":
                j = a.start("refresh", a.refresh)
            elif path == "/api/download":
                j = a.download(list(body.get("keys", [])))
            elif path == "/api/ignore":
                return self._send(200, {"ignored": a.ignore(list(body.get("keys", [])))})
            elif path == "/api/quit":
                if a.job and a.job.running:
                    raise RuntimeError("an action is still running; wait for it to finish")
                self._send(200, {"stopped": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            elif path == "/api/close":
                return self._send(200, {"closed": a.close_missing(list(body.get("keys", [])))})
            elif path == "/api/unignore":
                j = a.unignore(list(body.get("keys", [])))
            elif path == "/api/redownload":
                j = a.redownload(body["key"])
            elif path == "/api/read":
                j = a.read(body["rel"])
            elif path == "/api/delete":
                return self._send(200, {"moved_to": a.delete(body["rel"])})
            else:
                return self._send(404, {"error": "not found"})
            return self._send(200, {"job": j.id})
        except (ValueError, KeyError, RuntimeError) as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})


def run(core, m, cfg, root, state, categories, week_rule, courses, folders, read_script, port=0, open_browser=True):
    app = App(core, m, cfg, root, state, categories, week_rule, courses, folders, read_script)
    print("Checking Moodle...")
    app.refresh()
    Handler.app = app
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    Handler.port = srv.server_address[1]
    url = f"http://127.0.0.1:{Handler.port}/?t={app.token}"
    print(f"\nGUI running at:\n  {url}\n(Ctrl+C to stop)")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        srv.server_close()
