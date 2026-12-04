# Coursekeep

Pick the Moodle files you want and drop them into your module folders. Coursekeep keeps a record of what Moodle has, so
nothing is downloaded twice. Terminal only, no dependencies, Python 3.9+. Read-only against Moodle.

Want a full app with a file browser, deadlines, a calendar and study notes? See [Studyhall](https://github.com/pierredelaguiche/studyhall)
([tour](https://pierredelaguiche.github.io/studyhall/)). Coursekeep is the small terminal tool for downloads only.

```
$ coursekeep
coursekeep 0.3.0
✓ Lancaster Moodle · Student

  LZSCC.323 Deep Learning   ████████████████████▒▒▒▒   14 here  3 new
  LZSCC.311 Security        ████████████████████████   22 here  up to date
```

**Renamed from moodle-tool (0.3.0).** The command is `coursekeep`; `moodle-tool` still works. `COURSEKEEP_HOME` and
`COURSEKEEP_QUIET` replace the `MOODLE_TOOL_*` names, which are still read. An existing `~/.config/moodle-tool` folder and an
overview README written by moodle-tool keep being used. Its files (`moodle_sync.config.json`, `.moodle_token`,
`.moodle_sync_state.json`) are renamed to the new names on the first run. If you installed with pipx: `pipx uninstall moodle-tool`, then
`pipx install -e .` again.

## Setup
    pipx install -e .        # brew install pipx, if you don't have it
    coursekeep setup         # asks for your Moodle address and download folder, then signs you in

The download folder holds one folder per module, each named with its module code first (`LZSCC.323 Deep Learning`).
Courses without a matching folder are skipped. Running `coursekeep` before setup starts setup for you.

| Command | Does |
|---|---|
| `coursekeep --folder ~/Documents/Uni/Year3` | Change the download folder |
| `coursekeep --site moodle.example.ac.uk` | Change the Moodle address |
| `coursekeep login` | Sign in to Moodle again |
| `coursekeep config` | Show the current settings |
| `coursekeep --list-courses` | Check which course matched which folder |

Without installing, `python3 -m coursekeep` in this folder works the same. The sign-in token is saved privately; treat it like a password.

## Use
| Command | Does |
|---|---|
| `coursekeep` | Picker: arrows move, Enter selects, `a` all, `n` none, `d` download, `q` quit |
| `coursekeep --dry-run` | List pending files; change nothing |
| `coursekeep --all` | Download everything pending, no picker (for scripts) |
| `coursekeep --course Deep` | Only courses whose name contains the text |
| `coursekeep --probe` | Read-only check of what the token can do (`coursekeep_probe_report.json`) |

Unselected files stay pending. `NO_COLOR` turns off colour; `COURSEKEEP_QUIET` skips the intro animation. Output is plain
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
`coursekeep.config.json`, `.coursekeep_token` and `.coursekeep_state.json`, all git-ignored, in the project folder (or
`~/.config/coursekeep` for a regular, non-editable install). `COURSEKEEP_HOME` overrides that; `MOODLE_TOKEN` can replace the token file. Deleting the state makes the tool rediscover
local matches. It is separate from Studyhall's database.

Config keys: `site_url`, `dest_root` (required), `exclude_course_ids`, `keywords`, `week_folders`.

## Safety
Writes only inside `dest_root`, through a temporary file, under a cross-process lock. Token and state files are private
(mode 0600). Notes, AI, calendar and audio live in the separate [Studyhall](https://github.com/pierredelaguiche/studyhall) project.

## Limits
- Needs the Moodle mobile web service enabled by the university.
- Downloads files in resources and folders. Not assignment attachments, Panopto or external links.

## Tests
    python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
    .venv/bin/python -m pytest

Tests run against a local mock Moodle with synthetic files.
