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
| d, or Enter on the bottom row | download the ticked files |
| q or Esc | quit without downloading |

- Files you don't tick stay **pending** and are offered again next run.
- Files you already have (downloaded by hand earlier) are recognised automatically and marked as downloaded.
- Files Moodle has changed since you got them show as `UPD`. The old copy is kept in `_old_versions/`.

Other commands:
    python3 moodle_sync.py --dry-run      # list pending files, change nothing (shows week/activity used for sorting)
    python3 moodle_sync.py --course Deep  # only one course
    python3 moodle_sync.py --all          # no picker: download everything pending (for scripts)
    python3 moodle_sync.py --list-courses # course -> folder mapping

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

## Duplicates
- A file already seen is never offered again, even if you move or rename it.
- A local file of the same size anywhere in the module folder counts as "already have it" (name checked first; under 10 KB the
  content hash is compared after download, and the copy is discarded if identical).
- The same file appearing twice on Moodle is saved once. Different files with the same name get a week-number prefix.

## Limits
- Needs the university to allow the Moodle mobile service.
- Covers files in resources and folders. Not downloaded: assignment attachments, Panopto/video links, external URLs.
- Run it by hand when you want new material. `--all` in a cron job would download everything new, picker skipped.
