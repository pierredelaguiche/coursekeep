"""A tiny stand-in for the Moodle web service (stdlib only). Synthetic data only: no real names, dates or tokens."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = "testtoken"


class MockMoodle:
    def __init__(self):
        self.courses = [{"id": 7, "fullname": "LZSCC.999 Test Module", "shortname": "LZSCC.999"}]
        self.sections = {7: []}          # courseid -> moodle section list
        self.blobs = {}                  # url path -> bytes
        self.calls = []
        self.srv = None

    def add_file(self, course, section, cmid, name, data, modname="Resource", modified=1_700_000_000, path="/"):
        sec = next((s for s in self.sections[course] if s["section"] == section), None)
        if sec is None:
            sec = {"section": section, "name": f"Week {section}", "modules": []}
            self.sections[course].append(sec)
        url = f"/pluginfile/{course}/{cmid}/{name.replace(' ', '_')}"
        self.blobs[url] = data
        mod = next((m for m in sec["modules"] if m["id"] == cmid), None)
        if mod is None:
            mod = {"id": cmid, "name": modname, "contents": []}
            sec["modules"].append(mod)
        mod["contents"].append({"type": "file", "filename": name, "filepath": path, "filesize": len(data),
                                "timemodified": modified, "fileurl": self.base + url})

    def start(self):
        mock = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                q = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
                fn = q.get("wsfunction")
                mock.calls.append(fn)
                if q.get("wstoken") != TOKEN:
                    return self._json({"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Invalid token"})
                if fn == "core_webservice_get_site_info":
                    return self._json({"sitename": "Mock", "fullname": "Test Student", "userid": 1})
                if fn == "core_enrol_get_users_courses":
                    return self._json(mock.courses)
                if fn == "core_course_get_contents":
                    return self._json(mock.sections[int(q["courseid"])])
                return self._json({"exception": "moodle_exception", "errorcode": "accessexception", "message": fn})

            def do_GET(self):
                u = urlparse(self.path)
                if parse_qs(u.query).get("token", [""])[0] != TOKEN or u.path not in mock.blobs:
                    self.send_response(403)
                    self.end_headers()
                    return
                b = mock.blobs[u.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
