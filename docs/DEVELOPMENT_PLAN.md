# moodle-tool: development plan

Handoff document. It is meant to be given to a fresh chat/engineer with no other context. Section 1-3 say what exists and
what is wanted; section 4 is the work breakdown; section 5-7 are decisions, risks and open questions.

Status date: 2026-10-18. Nothing in section 4 is built yet except where marked DONE / PARTIAL (see "Progress log" at the end of section 4).

---------------------------------------------------------------------------------------------------------------------

## 1. Product goal

A local app that pulls a student's university course material and deadlines from Moodle into their own folder tree,
tracks what is new / ignored / reviewed, and (new) turns it into a study workflow: a deadline calendar, notes stubs,
study packs for LLMs, a progress tracker and a built-in viewer/editor.

- Owner / first user: a third-year student at Lancaster University Leipzig (Moodle: `https://modules.lancaster.ac.uk`).
  Y3 is their last year. The reason to productionize is **classmates**: other students, other modules, same Moodle.
- Deadline: a usable multi-platform app with connectors "by the end of the year" (2026).
- Distribution: GitHub repo (currently private; to be made shareable). Docker is wanted mainly for classmates, not a hard
  requirement. If a simpler install achieves the same, prefer it.
- Privacy stance: every user runs their own instance on their own machine. Never a hosted multi-tenant service
  (it would store Moodle tokens). Tokens and course files never leave the machine except to an LLM endpoint the user opts into.

### Owner's working preferences (apply to every chat that continues this)
- Logic first, concise, no padding or flattery; stress-test ideas and say why something is weak.
- Calm, non-aggressive tone. Do not moralise; give reasoning and let them conclude.
- Never write messages/emails as the user. Do not read their Gmail or personal channels unless asked.
- They may check back later; summaries of what was verified vs. not verified matter.

---------------------------------------------------------------------------------------------------------------------

## 2. What exists today (DONE, tested against a mock Moodle, not yet on real data except the basics)

Repo folder name `moodle-tool`, Python 3 standard library only (plus optional `pymupdf` for the read command).

| File | Role |
|---|---|
| `moodle_sync.py` | core + CLI: `Moodle` REST client, token handshake, course->folder matching, keyword classifier, duplicate finder, relocate-on-move, week grouping, state scan/download, curses TUI (`--tui`), CLI flags |
| `moodle_gui.py` | local web GUI server (stdlib `ThreadingHTTPServer`): `Job`, `App`, `Handler`, `run()` |
| `gui.html` | single-page UI (vanilla JS, light/dark) |
| `read_command.py` | PDFs -> text (`formatted txt/<subfolder>.txt`, `misc.txt`); needs `pymupdf` |
| `moodle_probe.py` | NEW, read-only capability probe (`--probe`), see 4.0 |
| `README.md`, `moodle_sync.config.example.json`, `.gitignore` | docs / config template; real config, `.moodle_token`, `.moodle_sync_state.json` are git-ignored |

### Behaviour that must be preserved (regression list)
1. Only user-ticked files are downloaded. Unticked stay `pending` (shown as New). Ignored stay recorded as `ignored`.
2. **State records every Moodle file**, key `courseid:cmid:filepath+filename` (stable across Moodle's revision-number URL changes).
   Fields: `sig [timemodified, filesize]`, `path`, `section`, `adopted`, `status` (absent = downloaded, `pending`, `ignored`),
   `moodle_name`, `sec_name`, `size`, `first_seen`, `update_sig`.
3. Duplicate check across the WHOLE module folder before a file counts as new/ignored (`find_duplicate`): same stem+size >
   same filename any size > same size when >= 10,000 bytes; files already claimed by another Moodle key are skipped.
   Matched files get `adopted: true` and are labelled Matched/Downloaded. Small same-size files are verified by sha256 after download.
4. `relocate()`: a tracked file moved within the module folder is followed (path updated), not re-downloaded.
5. Layout: `<Module>/<Category>/<file>`. Category = first keyword hit over (file name, activity name, section name);
   numbered file names ("00 intro") -> Lectures; fallback `Other`; folder `.` = module root. Defaults: Exams, Ethics,
   Workshops, Coursework, Lectures, Examples. Config `keywords` overrides.
6. Week folders: >= 3 files of one category (Workshops, Lectures) from one Moodle week -> `<Category>/Week NN/`; existing
   week folders (`Week 1`, `week_02`, ...) are reused and, once present, receive new files immediately. Adopted files are never moved.
   Config `week_folders: {threshold, categories}`.
7. GUI statuses: New, Updated, Downloaded, Matched, Ignored, Missing (deleted locally), Local only (with creation date),
   Archived (`_old_versions`), Generated (`formatted txt`, Y3 `README.md`).
8. GUI actions: download selected (then re-check Moodle + reload), select all new/clear/folder checkbox, ignore selected,
   Un-ignore, Download again, Close missing (one/all; moves to ignored), Check Moodle, Reload desktop (disk only), Read button
   per folder, Delete (moves ONE regular file to Trash after confirm dialog), Quit.
9. GUI security: binds 127.0.0.1; random per-run token (`?t=` for the page, `X-Token` header for the API); Host header check;
   every path resolved and required to lie inside `dest_root`; delete never recurses.
10. Y3-level README only: tool writes `<dest_root>/README.md` only if absent or still carrying its first-line marker.
    (The owner has since replaced theirs with a hand-made directory tree; the tool must not overwrite it.)

### Config keys
`site_url`, `dest_root` (required, must exist), `exclude_course_ids`, `keywords`, `week_folders`, `read_command`, `tree_hide`.

### Token acquisition (a known gotcha, must survive into any onboarding UI)
`--get-token` opens `https://modules.lancaster.ac.uk/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=<n>`.
After login the browser tries to open `moodlemobile://token=<base64>` and fails (Firefox shows NS_ERROR_UNKNOWN_PROTOCOL).
The user copies that URL; decoding gives `md5(site+passport):::token`. Security-keys page does NOT show token values, and pasting
an RSS key gives `invalidtoken`. The handshake needs a manual paste step; a containerised/web onboarding must keep it.

### Test harness (currently NOT in the repo, must be ported first)
Lives only in a scratch directory: a mock Moodle (stdlib `http.server`, answers `core_webservice_get_site_info`,
`core_enrol_get_users_courses`, `core_course_get_contents`, serves PDFs) + Playwright/Chromium driving the GUI through
`--no-browser --port`. Scenarios already covered: API without token 403, bad Host 403, path-traversal delete 400, new files
shown at their future folder, matched file, select-all-new, download, unticked not downloaded, ignore persists, confirm dialog
(cancel/confirm), moved file followed, existing `week_02` reused, edited README not overwritten, Missing -> Close -> stays closed,
Quit exits the process. Task 1.3 ports these into `tests/`.

### Environment notes for whoever edits the owner's files through the Claude device bridge
Writes via `device_commit_files` sometimes did not take on the first call; always re-stage the file and compare byte counts,
and re-commit if stale. `device_bash` cannot reach mounted folders. This is tooling, not an app bug.

---------------------------------------------------------------------------------------------------------------------

## 3. Wanted features (owner's words, condensed) and decisions already taken

| # | Feature | Decisions so far |
|---|---|---|
| F1 | Deadlines + announcements via the Moodle token | Show in a Deadlines panel; write `.ics`. Weakness: deadlines that only exist in PDFs. |
| F2 | Study-pack builder | Select a week or module -> run Read on its PDFs -> one merged text file per week, paste-ready for a prompt. |
| F3 | Notes (manual) | **Changed 2026-10-18.** Not automatic, not from `TEMPLATE.tex`. One explicit command, `create notes`, reads a module's text and writes lecture notes, workshop summaries, workshop fill-in `.py` files (questions as comments), and a course study guide condensed from those. Large runs (always the study guide) ask for confirmation because of token cost. TTS (e.g. Kokoro) and LaTeX output are later. Replaces the old stub add/edit/delete design. |
| F4 | "What changed" digest | Log each run (new/updated/ignored/closed), History view. |
| F5 | Semester rollover | Archive a year and scaffold the next from the Moodle course list. Only matters for classmates. |
| F6 | Calendar page | Lists deadlines, creates events (also from notes once Read + summary has run), integrates with **Apple Calendar**. |
| F7 | Tracker page | Pipeline/roadmap: new files and updates, **how many weeks behind**, progress bar per course, short **to-do list per course**. |
| F8 | Viewer/editor | Overlay for reading/editing markdown, txt, pdf (and .py, .ics etc. as a plus), especially generated notes. Bonus: VS Code bridge (open folder/workspace, use as viewer). MacMD (a macOS Markdown editor) is the reference app; integrate with it where possible. |
| F9 | LLM integration | Sending text to an LLM endpoint is acceptable. Claude now; later local models and **opencode / odysseus** (assume OpenAI-compatible HTTP until confirmed). A set prompt generates notes/summaries. |
| F10 | Productionize | Connectors, multi-platform, Docker optional, proper GitHub project. |
| F11 | Earlier idea | Optime timetable -> calendar. The owner already linked Optime to Outlook; Outlook can sync to Apple Calendar natively (a setting, not code). Only build something if Optime exposes an ICS link they want merged into the Calendar page. |

Owner's answers: MacMD is a markdown editor; Docker is optional but motivated by classmates; notes stubs must add/edit/delete;
sending text to an LLM endpoint is fine (Claude now, local/opencode/odysseus later).

---------------------------------------------------------------------------------------------------------------------

## 4. Work breakdown

Conventions: **S** < half a day, **M** ~1-2 days, **L** ~3-5 days. "AC" = acceptance criteria. Each task lists dependencies.
Every task ships with tests (see 4.1) and a README/doc line.

### Phase 0: Facts before design (do first, 1 day)

**0.1 Run the Moodle capability probe (S) - tool DONE, run by the owner.**
`python3 moodle_sync.py --probe` calls read-only functions and writes `moodle_probe_report.json` with function availability,
counts and field names only (no values, no token). The report decides what is real:
- `mod_assign_get_assignments` (due dates, cut-off, submission types, intro attachments), `mod_assign_get_submission_status` (submitted?/graded?),
- `core_calendar_get_action_events_by_timesort` / `..._calendar_events` / monthly+upcoming views (events carry a URL, i.e. direct submission links),
- `mod_forum_get_forums_by_courses` + discussions (announcements forum has `type == "news"`),
- `mod_quiz_get_quizzes_by_courses` (quiz open/close times), `mod_url/page/lti/folder_get_*` (Panopto and external links),
- `core_course_get_updates_since` (cheap change detection), `core_completion_*` (Moodle's own completion tracking, a possible source of "reviewed"),
- `gradereport_user_get_grade_items` (grades), `core_enrol_get_users_courses` fields (`startdate`, `enddate`, `progress`),
- `core_course_get_contents` module fields (`url`, `modname`, `dates`, `completion`, `availability`),
- presence of write functions (`mod_assign_save_submission`, `core_files_upload`, `core_calendar_get_calendar_export_token`, ...). Never called.
AC: the report exists; a one-page "capabilities" note is added to the repo docs listing what works for this university,
and tasks 2.x are adjusted: anything marked `not_enabled`/`error` is dropped or downgraded to "manual entry".
Also check: does Moodle's own iCal export (`/calendar/export.php`) give a usable feed? It would be an alternative to building one.
Submission links can be built as `<site>/mod/assign/view.php?id=<cmid>` from module data even if submission functions are not enabled.

**0.2 Notes format (S) - RESOLVED 2026-10-18.** Notes are Markdown, written only when the user runs `create notes`; `TEMPLATE.tex` is not used. Kept for the later LaTeX integration: the template is Harvard-style `article` (biblatex authoryear-ibid, biber, `sample.bib`) with placeholders `SHORT TITLE`, `00.00.2000`, footer `Journal / Module`, and a **hard-coded author email**. When LaTeX output is built, author/email must come from config and the shared repo must not ship the owner's email.

### Phase 1: Foundations (before features; ~1 week)

**1.1 Package layout (M).** Move from two scripts to a package without changing behaviour:
```
moodle_tool/            (python package)
  core/      moodle.py, classify.py, duplicates.py, weeks.py, scan.py, download.py, state.py
  connectors/  base.py (interfaces), moodle_source.py, ics_sink.py, ...
  services/  deadlines.py, tracker.py, notes.py, studypack.py, history.py
  llm/       base.py, claude.py, openai_compat.py
  web/       server.py, api.py, static/ (gui)
  cli.py
tests/  docs/  docker/  pyproject.toml
```
Keep `python3 moodle_sync.py` working as a thin shim. AC: all section-2 behaviours pass the ported tests unchanged.

**1.2 Storage (M).** Keep the JSON state file as the file-tracking source of truth (it is already user-facing and tested);
add **SQLite** (`moodle_tool.db`, in a data directory) for new data: `deadlines`, `events`, `announcements`, `reviewed`, `todos`,
`notes_manifest`, `runs`, `changes`, `settings`, `term`. Versioned migrations (simple `schema_version` table). AC: fresh
install creates the DB; migrations idempotent; one place resolves the data dir (`MOODLE_TOOL_HOME`, default OS-appropriate).

**1.3 Port the test harness (M).** `tests/mock_moodle.py` (serve recorded/sanitised fixtures, including assignments, calendar
and forum payloads once 0.1 shows their shape), `tests/e2e/` Playwright, `tests/unit/` for `classify`, `find_duplicate`, `relocate`,
`week_dir`, `regroup`, ICS generation. Add fixtures from the probe's field lists (no personal values). CI in 1.6.

**1.4 HostBridge abstraction (S).** Everything that needs the host OS goes behind one interface: `trash(path)`,
`open_in_editor(path, app)`, `reveal(path)`, `open_in_vscode(path)`, `add_to_calendar(...)`. Implementations: `NativeMac`,
`NativeWindows`, `NativeLinux`, `Container` (no-ops or file-based fallbacks, e.g. trash -> `<root>/.trash/`). Reason: Docker
cannot call Finder, `open -a`, VS Code, or EventKit. All later features call HostBridge only.

**1.5 Connector interfaces (M).** Define, with Moodle as the first implementation, so classmates/other universities can add more:
```
SourceConnector   list_courses() list_items(course) download(item, dest) capabilities()
DeadlineSource    list_deadlines(since) -> [Deadline]
AnnouncementSource list_announcements(since)
CalendarSink      upsert(events) delete(uids)        # ICS feed, CalDAV, Outlook(Graph), Google
NotesStore        list/read/write/delete             # filesystem now; Obsidian vault is just a folder
LLMProvider       complete(prompt, system, max_tokens) -> text ; estimate_tokens(text)
```
`capabilities()` lets the UI hide features a source cannot provide (driven by the probe in 0.1). AC: Moodle implements Source,
DeadlineSource, AnnouncementSource; the GUI only talks to interfaces.

**1.6 CI + repo hygiene (S-M).** GitHub Actions: ruff + pytest + Playwright smoke + Docker build; pre-commit; `pyproject.toml`
with extras `[pdf]`, `[llm]`; CHANGELOG, SECURITY.md (token handling), CONTRIBUTING, issue templates, LICENSE (see Q5).
Secret scan in CI (token pattern, e-mail) and a check that no `moodle_sync.config.json` / `.moodle_token` / state / probe report is tracked.

**1.7 Docker (M, can run parallel).** Image with Python + pymupdf; compose file mounting (a) the user's study root, (b) a data dir,
(c) the token as a secret file; publish `127.0.0.1:PORT` only; non-root user; healthcheck. Container caveats the features must respect:
no Finder/Trash (HostBridge), no `open -a`, no EventKit, clickable `vscode://` links need host path mapping (setting `host_root`).
Token handshake is manual-paste in the UI (see section 2). Also document the non-Docker route (`pipx install moodle-tool`) as the
default for macOS/Linux users who have Python.

### Phase 2: Deadlines, announcements, Calendar (F1, F6, part of F11)

**2.1 Deadline ingestion (M).** Depends 0.1, 1.2, 1.5. Pull assignments (due, cut-off, allow-from, type), quiz open/close,
and calendar action events. Store `Deadline{id (stable: course:cmid:type), course, title, due_ts, url, kind, source, status
(open/submitted/graded/overdue/hidden), first_seen, updated}`. Submission status from `mod_assign_get_submission_status` where
available. Handle changes (due date moved) -> new row in `changes`. AC: unit tests on fixtures; a moved due date is detected and logged.

**2.2 Announcements (S-M).** Fetch `news` forum discussions per course, store subject + message HTML + time, mark read in-app.
Detect deadline-like text (see 5.1). AC: new announcement appears in History and a badge on the Calendar/Tracker page.

**2.3 Calendar page (M).** Month/agenda view; filters per course/kind; each deadline has "Open in Moodle" (event URL or
`mod/assign/view.php?id=cmid`), mark done, hide, add note. Manual event creation (title/date/course). AC: works with zero
Moodle deadlines (manual only).

**2.4 ICS export + Apple Calendar (M).**
- Generate RFC 5545 `.ics` with stable `UID`s (`<deadline-id>@moodle-tool`), `Europe/Berlin` VTIMEZONE (or UTC), `VALARM` (default 1 day + 1 hour before),
  `URL`, `CATEGORIES` = course code, `STATUS`. Updates keep the same UID and bump `SEQUENCE`; deletions emit `STATUS:CANCELLED`.
- Endpoints: `/calendar.ics` (secret URL token), plus "Download .ics" for one-off import.
- **Pitfall:** if the Apple Calendar subscription is stored in iCloud, Apple's servers fetch the URL and cannot reach
  `localhost`. The subscription must be created under **On My Mac**, or use CalDAV/Radicale, or a host helper that writes via EventKit (native only, through HostBridge).
  Phones will not see an "On My Mac" calendar. Document this clearly and offer: feed (read-only), file import, optional Radicale CalDAV container.
- Optional later connectors (each a CalendarSink): Microsoft Graph (Outlook; may need tenant consent that students lack),
  Google Calendar, CalDAV. If the owner provides the Optime ICS link, show it read-only on the page (do not rewrite it).
AC: feed validates with an ICS validator, imports into Apple Calendar without duplicates on re-import, and a moved deadline updates in place.

**2.5 Notification hooks (S, optional).** On new/changed deadline: desktop notification via HostBridge, plus webhook/ntfy later.

### Phase 3: Viewer / editor and the VS Code bridge (F8)

**3.1 File viewer overlay (M).** Open any file in the tree in a side panel/overlay: markdown (rendered + source), txt, `.py/.tex/.json/.ics` with syntax
highlighting (CodeMirror 6, vendored, no CDN at runtime for offline use), images, PDF (PDF.js, vendored), `.ics` rendered as an event list.
Read-only by default; an Edit toggle for text types. Size cap with "open externally" fallback.

**3.2 Safe editing API (M).** `GET/PUT /api/file?rel=`: path validated inside the root, no symlink escapes, text types only,
UTF-8, max size, writes atomic (temp + rename), **conflict check using mtime/hash** (reject if the file changed on disk since it was loaded),
optional automatic `.bak` for generated notes. Create/rename/delete files and folders (delete via HostBridge trash + confirm, as today).

**3.3 Markdown niceties (S-M).** Live preview, KaTeX for formulas (lecture notes), checklist toggles, internal links between notes,
"jump to source PDF" link when a note was generated from a file.

**3.4 External editor and VS Code bridge (S-M).** Buttons: "Open in VS Code" (`vscode://file/<abs-path>` or `code <path>` when native),
"Open folder in VS Code", "Open in MacMD" (`open -a MacMD <path>` natively; not possible from a container). Generate
`<root>/<name>.code-workspace` (multi-root: one folder per module, sensible `files.exclude` for `_old_versions`, `formatted txt`) and a
button "Open Y3 as workspace". Settings: preferred editor command template; `host_root` path mapping for container installs.
Verify the exact MacMD launch method (Q1) before building; fall back to "Reveal in Finder".
AC: native macOS opens files in both apps; container shows copyable host paths/`vscode://` links instead of failing.

### Phase 4: LLM layer, notes, study packs (F2, F3, F9, part of F6)

**4.1 LLM provider layer (M). PARTIAL: DONE for notes (`moodle_tool/llm.py`).** Built: Claude + OpenAI-compatible providers, retries, disk cache keyed on (provider, model, system, prompt, max_tokens), key from env or git-ignored `llm.key_file`, token estimate. Not built: OS keyring, temperature setting, per-module "may send to LLM" toggle (today the plan printout names the destination and a remote run must be confirmed if big; see Q7), preview of the exact prompt. `LLMProvider` with `ClaudeProvider` (Anthropic API) and `OpenAICompatProvider` (base URL + key + model;
covers Ollama, LM Studio, llama.cpp server, and opencode/odysseus if they expose that API: confirm in Q3). Settings per user:
provider, model, base URL, key (stored via OS keyring when possible, else a 0600 file; never in the repo), max tokens, temperature.
Cost/size guard: show token estimate and require confirmation above a threshold; chunk long inputs; cache results by content hash +
prompt version so re-running is free. Redact nothing automatically, but show exactly what will be sent (preview button).
Privacy gate: per-module opt-in toggle "may send to LLM" (see Q7 about university policy on third-party AI).

**4.2 Study-pack builder (M).** Depends 4.1 only for the optional summary; the plain pack needs only `read_command`.
Select a week/module/folder in the tree -> pack. Output `<module>/Study packs/Week NN.md` (and `.txt`): front matter
(course, week, source files, generated at, tool version), then per file `## <file>` with page markers (`<!-- p.12 -->`) so answers can cite pages.
Reuse `read_command` extraction; improve slide handling (join fragments per page, drop repeated headers/footers, keep slide titles).
Options: with/without LLM summary; token estimate; "copy to clipboard"; the folder is treated as Generated in the tree.
AC: deterministic output for the same inputs; re-running updates only changed weeks.

**4.3 `create notes` command (M). DONE v1 (`moodle_tool/notes.py`, `notes_cli.py`, `prompts.py`, `extract.py`; CLI `python3 moodle_sync.py --create-notes MODULE`).**
Manual only: nothing runs after a download or check. Per module it writes under `<module>/Notes/`:
- `Lectures/<lecture>.md` lecture notes (`--what lectures`),
- `Workshops/<workshop> - summary.md` (`--what summaries`) and `Workshops/<workshop>.py`, a fill-in file with the questions as comments and `TODO` stubs, no solutions (`--what code`; `--what workshops` = both),
- `Study guide.md` (`--what guide`), built from the generated notes and summaries on disk, not from raw PDFs (cheaper, and it reflects edits you made). If they exceed `notes.max_input_tokens` it writes partial guides and merges them.
- `--week N` limits lectures/workshops; `--dry-run` prints the plan and calls nothing; `--yes` skips the question; `--force` regenerates and replaces edited files (keeps `.bak`).
Token guard: the plan lists every file with an input estimate and output ceiling, names the destination (and says when it is local), and asks first when the run includes the study guide or exceeds `notes.confirm_tokens` (default 30,000 input tokens). Non-interactive runs without `--yes` cancel.
Safety: a file that is not in `Notes/.moodle-tool-notes.json`, or whose hash differs from what the tool wrote, is never overwritten without `--force`; unchanged jobs are skipped for free (input hash + prompt version); image-only PDFs are skipped with a note; sources longer than the request limit are split; truncated model output is flagged in the file; generated `.py` is compiled and written with a warning if it does not parse. Prompts are versioned and overridable via `notes.prompts_dir`.
Known limits: slide text only (diagrams/images are not read; image-only pages are marked `no text`); token estimate is chars/4 (+/-30%); no `.tex`; no GUI button yet.
Tests: `tests/unit/test_notes.py`, `test_llm.py` (20 + 6).

**4.4 Notes follow-ups (not started).**
- GUI: a "Create notes" action per module/week using the same planner (plan -> confirm -> run), reusing the job log.
- Deadline/to-do extraction from notes as *proposed* events (a separate, explicit step; never part of default `create notes`). Evidence quote + page stored; regex fallback without an LLM (see 5.1).
- Workshop answers check: run the generated `.py` stubs against the student's fill-in? Out of scope unless asked.
- LaTeX output (`--format tex`) from `TEMPLATE.tex`: see 0.2 for the email caveat.
- Hand-edited notes stay hand-edited; if the source PDF changes, the plan shows `KEPT` and `--force` is the only way to regenerate.

**4.5 Text-to-speech (future).** `TTSProvider.synthesize(text, voice) -> audio file`, first implementation a local Kokoro engine (no network). Input: the study guide or a lecture note (markdown stripped to speakable text: drop front matter, code blocks, citations like `(p.4)`, read formulas via a small LaTeX-to-words pass). Output `Notes/Audio/<name>.wav|mp3`, recorded in the same notes manifest so it is skipped when the note is unchanged. Same manual-command rule and a size estimate (characters -> minutes) before running. Open points: Kokoro install weight on Windows/Linux, chunking at sentence boundaries, how formulas are spoken.

### Phase 5: Tracker (F7)

**5.1 Term model (S).** `term` table/config: start date (week 1 Monday), number of teaching weeks, reading/break weeks. Default
from `core_enrol_get_users_courses.startdate/enddate` if the probe shows they are filled; else ask once.

**5.2 Reviewed tracking (M).** Definition problem: the tool cannot know what was read. Support, in this priority:
1. manual tick per file or per week (stored in `reviewed`),
2. auto-tick when a hand-written or edited note exists for that week (a note the tool generated and you never touched proves nothing; `Notes/.moodle-tool-notes.json` says which is which),
3. Moodle completion data (if the probe says `core_completion_*` works and the course uses it).
Setting chooses the rule; the UI shows which rule produced each tick.

**5.3 Metrics (M).** Per course: released items (from Moodle sections up to today), reviewed items, `progress = reviewed / released`.
`weeks_behind = current_week - min(week with any unreviewed released item)`, clamped >= 0; also "items waiting" and "oldest unreviewed".
Show a progress bar per course and an overall bar; colour by thresholds. AC: unit tests with synthetic terms/weeks including breaks and week 0.

**5.4 Tracker page (M).** Columns/rows per course: new files, updates, ignored count, next deadline, progress bar, weeks behind, shortcuts to
the folder, study pack, notes. A roadmap strip (weeks 1..N with released/reviewed dots). Click-through to the Files page filtered to that course.

**5.5 Per-course to-do list (S-M).** Small list per course (`todos`: text, done, optional due date and link). Can be fed from 4.4 suggestions
("confirm to add"). Due dates appear on the Calendar page. AC: CRUD, persists, shown on the Tracker page and in the course folder view.

### Phase 6: History digest (F4) (S-M)

**6.1** Record every run: `runs(id, started, source, ok, error)` and `changes(run_id, kind: new|updated|ignored|closed|deleted|moved|deadline_changed|announcement,
course, path/key, detail)`. **6.2** History view: grouped by day, filter by course/kind, "since last visit" banner; export as Markdown.
Feeds notifications (2.5). AC: a download, an ignore, a close and a due-date change each produce exactly one change row.

### Phase 7: Onboarding, classmates, rollover, connectors (F5, F10)

**7.1 First-run wizard (M-L).** Steps: site URL -> token (handshake with the manual paste step) -> choose study root -> map courses to folders
(**auto-create** `<CODE> <Name>` folders for courses with no match, today those are ignored) -> pick categories/keywords -> optional LLM and calendar setup.
Writes config. Must work on macOS, Windows, Linux (paths, trash, line endings, `\\` handling, case-insensitive FS; test the duplicate/relocate logic on Windows paths).
**7.2 Multi-site support (S).** `site_url` already configurable; check the token flow and the mobile service on another Moodle; document it so other universities can use it.
**7.3 Semester rollover (M).** Wizard: archive current root to `Archive/<year>`, create next-year folders from the new course list, carry over config, reset term, keep ignored rules
optional. Dry-run preview.
**7.4 Packaging (M).** `pipx`/PyPI package, Docker image on GHCR, optional macOS/Windows single-file bundle later (PyInstaller) if Python installs are a classmate blocker.
**7.5 Docs site (S).** README quickstart (2 commands), "get your token" walkthrough with screenshots, FAQ (Apple Calendar On-My-Mac pitfall, Trash in Docker),
privacy statement.

### Phase 8: Stretch
Submission helper (open submission page, checklist before submit; actual submission only if write functions are enabled, and then only with an explicit confirm; probably skip),
grade tracker (`gradereport_*`), Panopto/video link list, Obsidian vault compatibility, mobile-friendly responsive layout, Teams/other sources via SourceConnector, plugin entry points.

### Progress log (updated 2026-10-18)
| Task | State | Notes |
|---|---|---|
| 0.1 probe | tool done, **report not run/received yet** | blocks 2.x / 5.x detailing (Q10) |
| 0.2 notes format | resolved | Markdown, manual |
| 1.1 package layout | **PARTIAL** | new code lives in `moodle_tool/`; `moodle_sync.py` / `moodle_gui.py` / `gui.html` deliberately not moved yet, so behaviour could not regress. Move after tests (below) are green in CI |
| 1.3 tests | **PARTIAL** | `tests/mock_moodle.py` (stdlib mock), `tests/unit/test_sync_core.py` (22 tests: classify, duplicates, moves, updates, week folders, regroup, README, key stability, bad token). **Not ported:** the Playwright GUI scenarios (API 403s, bad Host, path-traversal delete, confirm dialog, Quit); they still exist only in the scratch directory |
| 4.1 / 4.3 | see above | |
| 1.2 SQLite, 1.4 HostBridge, 1.5 interfaces, 1.6 CI, 1.7 Docker | not started | |

### Suggested order and rough size
0 (1d) -> 1.1-1.6 (1w) -> 2.1-2.4 (1w) -> 5.1-5.5 (1w) -> 3.1-3.4 (1w) -> 4.1-4.4 (1-1.5w) -> 6 (3d) -> 1.7 + 7.x (1-1.5w). Phase 2 before Phase 5 because deadlines feed
the tracker; Phase 3 before Phase 4 because notes need an editor to be useful. Docker (1.7) is built early but only declared supported after Phase 7.

---------------------------------------------------------------------------------------------------------------------

## 5. Design notes and stress tests

5.1 **Deadlines in PDFs/announcements.** Expect misses. Treat extracted dates as *proposals* with evidence, never silent events.
5.2 **Reviewed vs read.** Whatever is chosen, show the rule; a progress bar that lies is worse than none.
5.3 **Moodle versions.** Field names differ between Moodle releases; read defensively (`.get`), record the `release` in the DB, and keep fixtures per version.
5.4 **Rate limits and politeness.** One request per function per course; cache with `core_course_get_updates_since`; configurable check interval; no polling under 15 min.
5.5 **Token security.** File mode 0600 or OS keyring; shown masked; "revoke/reset token" instructions (an earlier token may still sit in leftover folders on the owner's machine and should be reset);
never logged; the probe report and logs are free of tokens. CI scans for leaks.
5.6 **Local web UI exposure.** Keep 127.0.0.1 + per-run token + Host check. In Docker publish only on 127.0.0.1. Add CSRF-style protection if cookies are ever introduced (today the header token suffices).
5.7 **Editor risk.** Writes are the first place the tool changes user content beyond downloads: atomic writes, conflict checks, `.bak`, strict path validation, size/type limits, and tests for symlink and `..` escapes.
5.8 **Docker is not free.** Bind mounts on macOS are slow for big trees, host integration (Trash, `open`, EventKit, `vscode://`) is lost, and the token handshake needs manual paste.
The HostBridge makes both modes work; ship native first, container as the classmate-friendly path.
5.9 **Copyright / policy.** Course material is the university's. The tool stores only on the user's machine; sending it to a third-party LLM may conflict with university AI policy, so keep it opt-in per module with a visible notice (Q7).
5.10 **Stable IDs everywhere.** Deadlines, events, stubs and todos need IDs that survive renames and Moodle revision bumps (same idea as the file key).
5.11 **Do not ship personal data.** Remove the owner's email from `TEMPLATE.tex`-derived defaults, fixtures, docs and tests; fixtures must be synthetic.

---------------------------------------------------------------------------------------------------------------------

## 6. Definition of done for "v1.0 for classmates"
- Fresh machine, `docker compose up` or `pipx install`, wizard completes in < 10 minutes, first sync shows their courses.
- Files, Deadlines/Calendar (ICS), Tracker, Viewer/editor, History work without any LLM.
- LLM features are optional and gated; notes stubs reconcile without data loss.
- CI green; tests cover the regression list in section 2 plus each new service; docs cover token, Apple Calendar and Docker pitfalls.
- No secrets or personal data in the repo history.

---------------------------------------------------------------------------------------------------------------------

## 7. Open questions (defaults in brackets so work can proceed)

| Id | Question | Default if unanswered |
|---|---|---|
| Q1 | How is MacMD launched/what URL scheme does it support, and is VS Code `code` on PATH? | `open -a MacMD <file>`, `vscode://file/<path>`; fall back to "Reveal in Finder" |
| Q2 | Notes format | RESOLVED: Markdown only, on request; `.tex` later (see 0.2, 4.4) |
| Q3 | opencode / odysseus: do they expose an OpenAI-compatible API (URL, auth)? | treat as OpenAI-compatible with configurable base URL |
| Q4 | Does Optime offer an ICS link? Merge it read-only into the Calendar page? | skip; rely on Outlook -> Apple sync |
| Q5 | Licence and public/private timeline for the repo? | MIT, private until Phase 1 + 2 are done |
| Q6 | Which OSes must classmates run on (macOS / Windows / Linux)? | all three; Docker for Windows users |
| Q7 | University policy on uploading course material to third-party AI services? | per-module opt-in, local LLM recommended |
| Q8 | Apple Calendar: read-only feed OK, or must events be editable in the Calendar app? | read-only feed ("On My Mac"), optional Radicale CalDAV later |
| Q9 | Project name/branding for release? | `moodle-tool` |
| Q10 | Probe results: which of the probed functions work at Lancaster? | blocks Phase 2/5 detailing; run 0.1 first |
