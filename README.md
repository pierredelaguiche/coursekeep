# moodle-tool

Pick which Moodle files to download into your module folders. Nothing is downloaded unless you tick it.

## Use
    python3 moodle_sync.py

A list of pending files appears, grouped by course:

| Key | Action |
|---|---|
| ↑ / ↓ | move (PgUp/PgDn, Home/End also work) |
| Enter | tick / untick a file; on a course heading: tick the whole course |
| ← / → | collapse / expand a course |
| a / n | tick all / none |
| d, or Enter on the "Download" row | download the ticked files |
| r, or Enter on the "Run read command" row | choose any folder under your dest_root and convert its PDFs to text (see below) |
| q or Esc | quit without downloading |

- Files you don't tick stay **pending** and are offered again next run.
- Files you already have (downloaded by hand earlier) are recognised automatically and marked as downloaded.
- Files Moodle has changed since you got them show as `UPD`. The old copy is kept in `_old_versions/`.

Other commands:
    python3 moodle_sync.py --dry-run      # list pending files, change nothing (shows week/activity used for sorting)
    python3 moodle_sync.py --course Deep  # only one course
    python3 moodle_sync.py --all          # no picker: download everything pending (for scripts)
    python3 moodle_sync.py --list-courses # course -> folder mapping
    python3 moodle_sync.py --read "LZSCC.323 Deep Learning"   # run the read command on a folder without the UI

## One-time setup
1. Copy `moodle_sync.config.example.json` to `moodle_sync.config.json` (your own copy; it is git-ignored) and set `site_url` (your Moodle address) and `dest_root` (the folder that contains one folder per module,
   e.g. `~/Documents/Uni/Year3`). Each module folder's name must start with its module code, e.g. `LZSCC.323 Deep Learning`.
2. `python3 moodle_sync.py --get-token` and follow the prompts (browser login handshake). It saves `.moodle_token`;
   treat that file like a password. The Security keys page does not show token values.
3. `python3 moodle_sync.py --list-courses` to check each course maps to a folder.

Courses map to folders by module code (letters+digits as in the Moodle course name) (`LZSCC.323` -> `LZSCC.323 Deep Learning`). Courses without a matching folder are ignored.

## Where files go
Always inside the course's own folder: `<module folder>/<category>/<file>`. Category = first keyword hit, checking the
file name, then the activity name, then the week/section title:

| Folder | Keywords (defaults) |
|---|---|
| module folder itself | handbook, module guide |
| Exams | exam, mock, past paper |
| Ethics | ethics, consent, information sheet, participant |
| Workshops | workshop, lab, practical, tutorial, seminar, exercise, worksheet |
| Coursework | coursework, assignment, assessment, dissertation, proposal, specification |
| Lectures | lecture, slides, lec; also file names starting with a number ("00 intro") |
| Examples | past/previous project, exemplar |
| Other | everything else |

Change rules in `"keywords"` in the config, e.g. `"keywords": {"Workshops": ["workshop", "wksp", "lab"]}`
(replaces that folder's list; a new key adds a new folder; use `"Handbooks": ["handbook"]` to keep handbooks in a subfolder).

## Week folders
When 3 or more files of the same category (Workshops or Lectures) come from the same Moodle week, they are grouped into
`<category>/Week NN/`. This also moves that week's earlier downloaded files once the third one appears.
One lecture PDF per week stays flat in `Lectures/`. Files you already had before using the tool are never moved.
Change it in the config: `"week_folders": {"threshold": 3, "categories": ["Workshops", "Lectures"]}`
(set `"threshold": 0` to turn it off, or list only `["Workshops"]`).

## Read command (PDFs -> text)
`read_command.py` (bundled) converts the PDFs in a folder into text files: each sub-folder becomes one `.txt` in a
`formatted txt/` folder inside the folder you chose, and PDFs at its top level go to `misc.txt`. Archived `_old_versions/` are skipped.
Needs `python3 -m pip install pymupdf`. Use another script by setting `"read_command": "/path/to/script.py"` in the config.

## Duplicates
- A file already seen is never offered again, even if you move or rename it.
- A local file of the same size anywhere in the module folder counts as "already have it" (name checked first; under 10 KB the
  content hash is compared after download, and the copy is discarded if identical).
- The same file appearing twice on Moodle is saved once. Different files with the same name get a week-number prefix.

## Limits
- Needs the university to allow the Moodle mobile service.
- Covers files in resources and folders. Not downloaded: assignment attachments, Panopto/video links, external URLs.
- Run it by hand when you want new material. `--all` in a cron job would download everything new, picker skipped.

## Browser GUI (default)

`python3 moodle_sync.py` scans Moodle, then opens a local page (127.0.0.1 only) showing the whole `dest_root` tree:

- **New** Moodle uploads, placed in the folder they will be downloaded to (tick to download)
- **Updated**, **Downloaded**, **Matched** (already on disk), **Missing** (deleted locally), **Ignored** (from earlier runs)
- **Local only** files, with creation date
- **Read** button on any folder runs `read_command.py` (needs `pip install pymupdf`)
- **Ignore selected** hides several new files at once; **Reload desktop** re-reads your folders without contacting Moodle; **Check Moodle** asks Moodle; **Download selected** downloads, then re-checks Moodle and reloads; **Quit** stops the tool
- **Missing** filter: files you deleted yourself. **Download again**, or **Close** (one, or **Close all**) to accept the deletion; closed files move to Ignored and are not downloaded again
- **Delete** moves a single file to the Trash after a confirmation box (on macOS, Finder may ask for Automation permission the first time)

The state file (`.moodle_sync_state.json`) records every file Moodle lists, with a status (`downloaded`, `pending`, `ignored`).

Flags: `--tui` (terminal picker), `--no-browser`, `--port N`, `--dry-run`, `--all`, `--read FOLDER`. Config key `tree_hide` lists extra folder names to hide.

Security: the server binds to localhost, uses a per-run random token, checks the Host header, and only touches paths inside `dest_root`.

## Duplicates and structure

Before a Moodle file counts as new (or stays ignored), the whole module folder is searched for a copy: same name and size, same file name in any subfolder, or an identical size for files over 10 KB. A copy anywhere is marked downloaded. Files you move inside the module are followed.

The tool writes one `README.md` at the top of `dest_root` (Y3) describing the folder layout below it (`<module>/<Category>/Week NN/`). It never overwrites a README you edited (delete the first line marker to take it over). Existing week folders such as `Week 1` or `week_02` are reused.
