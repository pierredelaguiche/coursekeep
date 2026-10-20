# moodle-tool

Download only the Moodle files you choose into your module folders, and keep a record of everything Moodle has so
nothing is downloaded twice. Runs as a small page in your browser (localhost only).

## Setup (once)
1. Copy `moodle_sync.config.example.json` to `moodle_sync.config.json` (your own copy; it is git-ignored) and set
   `site_url` (your Moodle address) and `dest_root` (the folder that holds one folder per module, e.g. `~/Documents/Uni/Year3`).
   Each module folder's name must start with its module code, e.g. `LZSCC.323 Deep Learning`.
2. `python3 moodle_sync.py --get-token` and follow the prompts (browser login). This saves `.moodle_token`;
   treat that file like a password.
3. `python3 moodle_sync.py --list-courses` to check each course maps to a folder.
4. Optional, for the Read button: `python3 -m pip install pymupdf`.

Courses map to folders by module code (`LZSCC.323` -> `LZSCC.323 Deep Learning`). Courses without a matching folder are ignored.

## Daily use
    python3 moodle_sync.py

The tool checks Moodle, then opens a page showing your whole `dest_root` tree. Every file has a label:

| Label | Meaning |
|---|---|
| New | on Moodle, not on your computer. Shown in the folder it would be downloaded to |
| Updated | Moodle changed it since you downloaded it (the old copy goes to `_old_versions/`) |
| Downloaded | downloaded by the tool |
| Matched | you already had it; found in the module folder and marked as downloaded |
| Ignored | you chose not to download it; stays listed, never offered again |
| Missing | the tool downloaded or matched it, but it is no longer on your computer |
| Local only | on your computer only (with its creation date); the tool never touches these |
| Generated | made by the tool (`formatted txt/`, the Y3 `README.md`) |

Buttons:
- **Download selected**: downloads the ticked files, then re-checks Moodle and reloads the folders. Untick files stay New.
- **Select all new / Clear**, and the checkbox on a folder ticks every new file inside it.
- **Ignore selected** / per-file **Ignore**: hide new files for good. **Un-ignore** brings them back.
- **Check Moodle**: ask Moodle what changed. **Reload desktop**: re-read your folders only (no Moodle call).
- **Missing** filter: files you deleted yourself. **Download again**, or **Close** (one, or **Close all**) to accept the
  deletion. Closed files move to Ignored and are not downloaded again.
- **Read** (on any folder): converts the PDFs in it to text with `read_command.py` (see below).
- **Delete** (per file): moves one file to the Trash after a confirmation box. On macOS, Finder may ask for Automation
  permission the first time.
- **Quit**: stops the tool.

Terminal picker instead of the page: `python3 moodle_sync.py --tui` (arrows, Enter to tick, `d` download, `r` read, `q` quit).

Other commands:

    python3 moodle_sync.py --dry-run         # list what is new, change nothing
    python3 moodle_sync.py --course Deep     # only courses whose name contains this
    python3 moodle_sync.py --all             # no picker: download everything new (for scripts)
    python3 moodle_sync.py --read "LZSCC.323 Deep Learning"   # run the read command without the page
    python3 moodle_sync.py --no-browser --port 8765           # don't open a browser; fixed port

## Where files go
`<module folder>/<category>/<file>`. The category is the first keyword hit, checking the file name, then the activity
name, then the Moodle section title:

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

Change the rules with `"keywords"` in the config, e.g. `"keywords": {"Workshops": ["workshop", "wksp", "lab"]}`
(replaces that folder's list; a new key adds a new folder).

### Week folders
When 3 or more files of the same category (Workshops or Lectures) come from the same Moodle week, they go into
`<category>/Week NN/` (for example `Workshops/Week 02/`). Earlier files of that week the tool downloaded are moved in too.
An existing folder for that week (`Week 1`, `week_02`, ...) is reused, and once it exists new files for that week go
straight into it. Files you already had are never moved. Change it with
`"week_folders": {"threshold": 3, "categories": ["Workshops", "Lectures"]}` (`"threshold": 0` turns it off).

### Y3 README
The tool writes one `README.md` at the top of `dest_root` explaining the layout below it. There are no READMEs in the
module folders. If you edit it by hand, the tool stops rewriting it (it only rewrites a README that still has its first-line marker).

## Duplicates and moved files
Before a Moodle file counts as new (or stays ignored), the whole module folder is searched for a copy. A file counts as a copy if it has:
1. the same name and size, or
2. the same file name in any subfolder (any size), or
3. the same size, for files over 10 KB.

A copy is marked Matched and never downloaded. A file already tied to one Moodle file is not reused for another.
Files you move inside the module are followed, not downloaded again. Files under 10 KB with the same size but a different
name are compared by content hash after download, and the copy is discarded if identical. The same file appearing twice on
Moodle is saved once.

## Read command (PDFs to text)
`read_command.py` converts the PDFs in a folder to text: each sub-folder becomes one `.txt` in a `formatted txt/` folder
inside the folder you chose, and PDFs at its top level go to `misc.txt`. `_old_versions/` is skipped. Needs `pymupdf`.
Use your own script with `"read_command": "/path/to/script.py"` in the config.

## Create notes (LLM, manual)
Turns a module's course files into study material. It never runs by itself: you call it, it shows a plan, and it asks
before spending a lot of tokens.

    python3 moodle_sync.py --create-notes LZSCC.323 --dry-run          # plan only: files, token estimate, destination. Sends nothing
    python3 moodle_sync.py --create-notes LZSCC.323 --what lectures    # lecture notes only
    python3 moodle_sync.py --create-notes LZSCC.323 --what workshops --week 4
    python3 moodle_sync.py --create-notes LZSCC.323                    # everything, incl. the study guide (asks first)

`MODULE` is a folder name under `dest_root` or any unique prefix (`LZSCC.323`). Output goes to `<module>/Notes/`:

| `--what` | Writes |
|---|---|
| `lectures` | `Notes/Lectures/<lecture>.md`: overview, key concepts, details, likely exam points; slide pages cited as (p.N) |
| `summaries` | `Notes/Workshops/<workshop> - summary.md`: goal, questions, what to revise, hints (no solutions) |
| `code` | `Notes/Workshops/<workshop>.py`: each question as a comment block with a `TODO` stub to fill in |
| `workshops` | `summaries` + `code` |
| `guide` | `Notes/Study guide.md`: week-by-week map, definitions and formulas, workshop skills, revision checklist. Built from the notes above, so run `lectures`/`summaries` first (or `all`) |
| `all` (default) | everything |

Reads PDFs from the folders named in `notes.lecture_dirs` / `notes.workshop_dirs` (default `Lectures`, `Workshops`; week
sub-folders included, `_old_versions` and `Notes` skipped). Needs `pymupdf`.

**Token guard.** The plan lists each file with an estimate (characters / 4, about +/-30%) and names where the text goes.
You are asked to confirm when the run includes the study guide or goes over `notes.confirm_tokens` (default 30,000 input
tokens). `--yes` skips the question; without a terminal and without `--yes`, it cancels. A source longer than
`notes.max_input_tokens` is split into parts.

**Your edits are safe.** A file you edited, or one the tool did not write, is never overwritten; the plan shows it as `KEPT`.
`--force` regenerates everything and replaces edited files, keeping a `.bak`. Re-running an unchanged module sends nothing
(answers are cached and unchanged jobs are skipped). Records are in `Notes/.moodle-tool-notes.json`.

**Privacy.** The text of the listed course files (and, for the guide, your generated notes) is sent to the endpoint printed in
the plan. Check your university's rules on third-party AI before using a remote model; a local model
(`openai_compat` with an `http://localhost` URL, e.g. Ollama) keeps everything on your machine.

Config (all optional except `llm`):

    "llm":   {"provider": "claude", "model": "claude-sonnet-5-5", "key_file": ".llm_key"}
    "llm":   {"provider": "openai_compat", "model": "qwen2.5:14b", "base_url": "http://localhost:11434/v1"}
    "notes": {"confirm_tokens": 30000, "max_input_tokens": 100000, "lecture_dirs": ["Lectures"],
              "workshop_dirs": ["Workshops"], "output_dir": "Notes", "prompts_dir": "prompts",
              "max_output": {"lecture_notes": 4000, "workshop_summary": 3000, "workshop_code": 4000, "study_guide": 8000}}

The API key comes from `ANTHROPIC_API_KEY` (or `LLM_API_KEY` / `OPENAI_API_KEY`), or from the file named by `llm.key_file`
(git-ignored; keep it private). It is never read from the config. To change a prompt, put `lecture_notes.md`,
`workshop_summary.md`, `workshop_code.md`, `study_guide.md` or `study_guide_merge.md` in `prompts_dir`; placeholders are
`{{module}} {{title}} {{week}} {{source}} {{part}} {{text}}`.

Limits: only slide/page text is read (diagrams and images are not; image-only pages are marked and skipped); check
generated notes against the slides before relying on them. Not built yet: GUI button, LaTeX output, text-to-speech.

## Tests
    python3 -m pip install pytest pymupdf
    python3 -m pytest tests

Uses a stdlib mock Moodle and mock LLM servers; no network, no real data.

## State file
`.moodle_sync_state.json` records every file Moodle lists, with its status (downloaded, pending, ignored), where it lives,
and when it was first seen. It is git-ignored. Deleting it makes the tool forget Ignored and Missing decisions; it will
re-match files already on disk.

## Config keys
`site_url`, `dest_root` (required), `exclude_course_ids`, `keywords`, `week_folders`, `read_command`, `tree_hide`, `llm`, `notes`
(extra folder names to hide from the tree; defaults hide `_moodle_sync`, `__pycache__`, `node_modules`).

## Security
The page listens on 127.0.0.1 only, needs a random per-run token, checks the Host header, and only touches paths inside
`dest_root`. Delete moves one file to the Trash and only after you confirm.

## Limits
- Needs the university to allow the Moodle mobile service.
- Covers files in resources and folders. Not downloaded: assignment attachments, Panopto/video links, external URLs.
- Run it by hand when you want new material. `--all` in a scheduled job downloads everything new with no picker.
