
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from coursekeep import sync as ms
from mock_moodle import TOKEN, MockMoodle

PDF = b"%PDF-1.4 " + b"x" * 20000


@pytest.fixture
def env(tmp_path):
    mock = MockMoodle().start()
    root = tmp_path / "Y3"
    folder = root / "LZSCC.999 Test Module"
    folder.mkdir(parents=True)
    state = {}
    m = ms.Moodle(mock.base, TOKEN)
    yield SimpleNamespace(mock=mock, root=root, folder=folder, state=state, m=m)
    mock.stop()


def scan(env, rule=None):
    courses = env.m.call("core_enrol_get_users_courses", userid=1)
    folders = [p for p in env.root.iterdir() if p.is_dir()]
    rule = rule or ms.DEFAULT_WEEK_RULE
    groups, adopted, unchanged, _d, cf = ms.scan(env.m, courses, folders, env.state, ms.DEFAULT_CATEGORIES, rule,
                                                 SimpleNamespace(course=None))
    for g in groups:
        for e in g["entries"]:
            e["_groups"] = groups
    return groups, adopted, unchanged, cf


def entries(groups):
    return {e["ct"]["filename"]: e for g in groups for e in g["entries"]}


def download(env, chosen):
    ms.STATE_PATH = env.root / "state.json"
    counts = {"new": 0, "upd": 0, "same": 0}
    ms.download_entries(env.m, chosen, env.state, counts)
    return counts



@pytest.mark.parametrize("fname,mod,sec,expect", [
    ("Workshop 3.pdf", "Resource", "Week 3", "Workshops"),
    ("00 intro.pdf", "x", "y", "Lectures"),
    ("notes.pdf", "Past Exam Papers", "Revision", "Exams"),
    ("lecture 2 slides.pdf", "x", "Workshop section", "Lectures"),
    ("misc.pdf", "Misc", "Misc", "Other"),
    ("Module Handbook.pdf", "x", "y", "."),
    ("labs.pdf", "x", "y", "Workshops"),
    ("tabulation.pdf", "x", "y", "Other"),
])
def test_classify(fname, mod, sec, expect):
    assert ms.classify(ms.DEFAULT_CATEGORIES, fname, mod, sec) == expect



def test_find_duplicate_priority(tmp_path):
    a, b, c = tmp_path / "a" / "Same Stem.pdf", tmp_path / "b" / "other name.pdf", tmp_path / "c" / "wanted.pdf"
    for p, n in ((a, 100), (b, 20000), (c, 5)):
        p.parent.mkdir()
        p.write_bytes(b"x" * n)
    idx = {100: [a], 20000: [b], 5: [c]}
    assert ms.find_duplicate(idx, set(), "same_stem.pdf", 100) == a
    assert ms.find_duplicate(idx, set(), "WANTED.PDF", 999) == c
    assert ms.find_duplicate(idx, set(), "new.pdf", 20000) == b
    assert ms.find_duplicate(idx, set(), "new.pdf", 100) is None
    assert ms.find_duplicate(idx, {str(a)}, "same_stem.pdf", 100) is None


def test_week_dir_reuses_existing(tmp_path):
    (tmp_path / "Workshops" / "week_02").mkdir(parents=True)
    assert ms.week_dir(tmp_path, "Workshops", 2).name == "week_02"
    assert ms.week_dir(tmp_path, "Workshops", 3).name == "Week 03"


def test_match_folder_by_module_code(tmp_path):
    f = tmp_path / "LZSCC.323 Deep Learning"
    assert ms.match_folder({"shortname": "LZSCC.323", "fullname": "x"}, [f]) == f
    assert ms.match_folder({"shortname": "LZSCC.999", "fullname": "x"}, [f]) is None



def test_new_files_are_pending_at_their_future_folder_and_nothing_downloads(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF)
    env.mock.add_file(7, 1, 101, "01 Intro.pdf", PDF + b"y")
    groups, adopted, unchanged, cf = scan(env)
    es = entries(groups)
    assert es["Workshop 1.pdf"]["dest"] == env.folder / "Workshops" / "Workshop 1.pdf"
    assert es["01 Intro.pdf"]["dest"] == env.folder / "Lectures" / "01 Intro.pdf"
    assert all(v["status"] == "pending" for v in env.state.values())
    assert not (env.folder / "Workshops").exists()


def test_only_ticked_files_download_and_unticked_stay_pending(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF)
    env.mock.add_file(7, 1, 101, "01 Intro.pdf", PDF + b"y")
    groups, *_ = scan(env)
    es = entries(groups)
    c = download(env, [es["Workshop 1.pdf"]])
    assert c["new"] == 1 and (env.folder / "Workshops" / "Workshop 1.pdf").read_bytes() == PDF
    assert not (env.folder / "Lectures").exists()
    scan(env)
    assert sorted(v.get("status", "downloaded") for v in env.state.values()) == ["downloaded", "pending"]


def test_existing_file_is_matched_not_new(env):
    (env.folder / "Misc").mkdir()
    (env.folder / "Misc" / "my copy of intro.pdf").write_bytes(PDF)
    env.mock.add_file(7, 1, 101, "01 Intro.pdf", PDF)
    groups, adopted, *_ = scan(env)
    assert adopted == 1 and not groups
    (v,) = env.state.values()
    assert v["adopted"] and Path(v["path"]).name == "my copy of intro.pdf"


def test_ignored_persists_across_scans(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF)
    scan(env)
    (k,) = env.state
    env.state[k]["status"] = "ignored"
    groups, *_ = scan(env)
    assert not groups and env.state[k]["status"] == "ignored"


def test_moved_file_is_followed_not_redownloaded(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF)
    groups, *_ = scan(env)
    download(env, list(entries(groups).values()))
    old = env.folder / "Workshops" / "Workshop 1.pdf"
    new = env.folder / "Coursework" / "Workshop 1.pdf"
    new.parent.mkdir()
    old.replace(new)
    groups, _a, unchanged, _ = scan(env)
    assert not groups and unchanged == 1
    assert Path(next(iter(env.state.values()))["path"]) == new


def test_updated_file_keeps_old_version(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF, modified=1_700_000_000)
    groups, *_ = scan(env)
    download(env, list(entries(groups).values()))
    env.mock.sections[7] = []
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF + b"NEW", modified=1_700_100_000)
    groups, *_ = scan(env)
    (e,) = [e for g in groups for e in g["entries"]]
    assert e["kind"] == "UPD"
    download(env, [e])
    assert (env.folder / "Workshops" / "Workshop 1.pdf").read_bytes().endswith(b"NEW")
    assert len(list((env.folder / "Workshops" / "_old_versions").glob("*.pdf"))) == 1


def test_week_folder_created_at_threshold_and_existing_reused(env):
    for i in range(3):
        env.mock.add_file(7, 2, 100 + i, f"Workshop 2 part {i}.pdf", PDF + bytes([i]))
    groups, *_ = scan(env)
    assert all(e["dest"].parent == env.folder / "Workshops" / "Week 02" for g in groups for e in g["entries"])

    (env.folder / "Lectures" / "week_03").mkdir(parents=True)
    env.mock.add_file(7, 3, 200, "Lecture 3.pdf", PDF + b"L")
    groups, *_ = scan(env)
    assert entries(groups)["Lecture 3.pdf"]["dest"].parent.name == "week_03"


def test_regroup_moves_flat_files_once_threshold_reached(env):
    for i in range(2):
        env.mock.add_file(7, 4, 300 + i, f"Workshop 4 part {i}.pdf", PDF + bytes([i + 10]))
    groups, *_ = scan(env)
    download(env, [e for g in groups for e in g["entries"]])
    assert all(Path(v["path"]).parent.name == "Workshops" for v in env.state.values())
    env.mock.add_file(7, 4, 302, "Workshop 4 part 2.pdf", PDF + bytes([99]))
    groups, _a, _u, cf = scan(env)
    download(env, [e for g in groups for e in g["entries"]])
    moved = ms.regroup(env.state, cf, ms.DEFAULT_WEEK_RULE)
    assert moved >= 2 and all(Path(v["path"]).parent.name == "Week 04" for v in env.state.values())


def test_state_key_survives_url_revision_change(env):
    env.mock.add_file(7, 1, 100, "Workshop 1.pdf", PDF)
    groups, *_ = scan(env)
    download(env, list(entries(groups).values()))
    keys = set(env.state)
    for s in env.mock.sections[7]:
        for mod in s["modules"]:
            for ct in mod["contents"]:
                ct["fileurl"] += "?forcedownload=1&rev=2"
    groups, _a, unchanged, _ = scan(env)
    assert not groups and unchanged == 1 and set(env.state) == keys


def test_bad_token_raises_clear_error(env):
    with pytest.raises(RuntimeError, match="invalidtoken"):
        ms.Moodle(env.mock.base, "wrong").call("core_webservice_get_site_info")


def test_generated_readme_never_overwrites_edited_one(env):
    ms.write_structure_readme(env.root, ms.DEFAULT_CATEGORIES, ms.DEFAULT_WEEK_RULE, {"7": env.folder})
    readme = env.root / "README.md"
    assert ms.README_MARK in readme.read_text()
    readme.write_text("my own tree")
    assert ms.write_structure_readme(env.root, ms.DEFAULT_CATEGORIES, ms.DEFAULT_WEEK_RULE, {}) is False
    assert readme.read_text() == "my own tree"


def test_readme_from_before_the_rename_is_still_updated(env):
    (env.root / "README.md").write_text(ms.OLD_MARKS[1] + "\n# old\n")
    assert ms.write_structure_readme(env.root, ms.DEFAULT_CATEGORIES, ms.DEFAULT_WEEK_RULE, {}) is not False
    assert (env.root / "README.md").read_text().startswith(ms.README_MARK)


def test_old_file_names_are_renamed_once(tmp_path):
    (tmp_path / "moodle_sync.config.json").write_text("{}")
    (tmp_path / ".moodle_sync_state.json").write_text("{}")
    (tmp_path / ".coursekeep_state.json").write_text('{"new": 1}')
    ms.migrate_names(tmp_path)
    assert (tmp_path / "coursekeep.config.json").exists() and not (tmp_path / "moodle_sync.config.json").exists()
    assert (tmp_path / ".coursekeep_state.json").read_text() == '{"new": 1}' and (tmp_path / ".moodle_sync_state.json").exists()


def test_failed_download_removes_partial_temporary_file(tmp_path):
    folder = tmp_path / "module"
    folder.mkdir()
    entry = {
        "folder": folder,
        "ct": {"fileurl": "https://example.invalid/file"},
        "prev": None,
        "dest": folder / "file.pdf",
        "_groups": [{"folder": folder, "index": {}}],
        "section": 1,
    }

    class FailedDownload:
        def download(self, url, path):
            path.write_bytes(b"partial")
            raise OSError("interrupted")

    ms._download_one(FailedDownload(), entry, {}, {"new": 0, "upd": 0, "same": 0})

    assert not list(folder.glob(".coursekeep_download.*.tmp"))
