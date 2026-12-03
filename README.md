# moodle-tool

Pick the Moodle files you want and drop them into your module folders. It keeps a record of what Moodle has, so nothing is
downloaded twice. Terminal only, no dependencies, Python 3.9+.

```
$ moodle-tool
moodle-tool 0.2.0
✓ Lancaster Moodle · Student

  LZSCC.323 Deep Learning   ████████████████████▒▒▒▒   14 here  3 new
  LZSCC.311 Security        ████████████████████████   22 here  up to date
```

## Setup
    pipx install -e .        # brew install pipx, if you don't have it
    moodle-tool setup        # asks for your Moodle address and download folder, then signs you in

The download folder holds one folder per module, each named with its module code first (`LZSCC.323 Deep Learning`).
Courses without a matching folder are skipped. Running `moodle-tool` before setup starts setup for you.

| Command | Does |
|---|---|
| `moodle-tool --folder ~/Documents/Uni/Year3` | Change the download folder |
| `moodle-tool --site moodle.example.ac.uk` | Change the Moodle address |
| `moodle-tool login` | Sign in to Moodle again |
| `moodle-tool config` | Show the current settings |
| `moodle-tool --list-courses` | Check which course matched which folder |

Without installing, `python3 moodle_sync.py` works the same. The sign-in token is saved privately; treat it like a password.

## Use
| Command | Does |
|---|---|
| `moodle-tool` | Picker: arrows move, Enter selects, `a` all, `n` none, `d` download, `q` quit |
| `moodle-tool --dry-run` | List pending files; change nothing |
| `moodle-tool --all` | Download everything pending, no picker (for scripts) |
| `moodle-tool --course Deep` | Only courses whose name contains the text |
| `moodle-tool --probe` | Read-only check of what the token can do (`moodle_probe_report.json`) |

Unselected files stay pending. `NO_COLOR` turns off colour; `MOODLE_TOOL_QUIET` skips the intro animation. Output is plain
when not attached to a terminal.

## Where files go
`<module folder>/<category>/<file>`. The category is the first keyword match in the file name, then the activity name,
then the Moodle section title:

| Folder | Default keywords |
|---|---|
| module folder itself | handbook, module guide |
| Exams | exam, mock, past paper |
| Ethics | ethics, consent, information sheet, participant |
| Workshops | workshop, lab, practical, tutorial, seminar, exercise, worksheet |
| Coursework | coursework, assignment, assessment, dissertation, proposal, specification |
| Lectures | lecture, slides, lec; file names starting with a number |
| Examples | past/previous project, exemplar |
| Other | everything else |

`"keywords": {"Workshops": ["workshop", "lab"]}` replaces a folder's list; a new key adds a folder.

**Week folders.** When 3 or more Workshops or Lectures files come from the same Moodle week, they go into
`<category>/Week NN/`, and files the tool downloaded earlier that week move in too. An existing week folder (`Week 1`,
`week_02`) is reused. Files you had yourself are never moved. Tune with `"week_folders": {"threshold": 3, "categories": [...]}`;
`0` turns it off.

**Overview.** The tool writes one `README.md` at the top of `dest_root` describing the layout. Delete its first line to
edit it yourself; the tool then leaves it alone.

## Duplicates and moved files
Before a file counts as new, the whole module folder is searched for a copy: same name and size, same name anywhere, or
same size above 10 KB. Copies are marked matched and not downloaded. Files you move inside a module are followed. Small
same-size files are compared by hash after download. A file posted twice on Moodle is saved once.

## Files it keeps
`moodle_sync.config.json`, `.moodle_token` and `.moodle_sync_state.json`, all git-ignored, in the project folder (or
`~/.config/moodle-tool` for a regular, non-editable install). `MOODLE_TOOL_HOME` overrides that; `MOODLE_TOKEN` can replace the token file. Deleting the state makes the tool rediscover
local matches. It is separate from `moodle-app`'s database.

Config keys: `site_url`, `dest_root` (required), `exclude_course_ids`, `keywords`, `week_folders`.

## Safety
Writes only inside `dest_root`, through a temporary file, under a cross-process lock. Token and state files are private
(mode 0600). Notes, AI, calendar and audio live in the separate `moodle-app` project.

## Limits
- Needs the Moodle mobile web service enabled by the university.
- Downloads files in resources and folders. Not assignment attachments, Panopto or external links.

## Tests
    python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
    .venv/bin/python -m pytest

Tests run against a local mock Moodle with synthetic files.
