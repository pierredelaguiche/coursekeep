from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_help_describes_the_cli_and_excludes_retired_features():
    here = Path(__file__).resolve().parents[2]
    out = subprocess.run(
        [sys.executable, "-m", "coursekeep", "--help"],
        cwd=str(here),
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0
    assert "download the course files you pick" in out.stdout and "--version" in out.stdout
    assert "--create-notes" not in out.stdout
    assert "--read" not in out.stdout
    assert "--port" not in out.stdout


def test_output_is_plain_when_piped_or_no_color(monkeypatch, capsys):
    from coursekeep import ui
    monkeypatch.setenv("NO_COLOR", "1")
    assert ui.paint("x", "red") == "x"
    ui.intro("9.9")
    ui.chart([("LZSCC.323 Deep Learning", 7, 3), ("LZSCC.321 Systems", 4, 0)])
    bar = ui.Progress(2)
    bar.start("a.pdf")
    bar.line("  + saved   a.pdf")
    bar.step()
    bar.close()
    out = capsys.readouterr().out
    assert "\033" not in out and "coursekeep 9.9" in out
    assert "3 new" in out and "up to date" in out and "+ saved   a.pdf" in out


def test_course_rows_count_files_on_disk_and_pending(tmp_path):
    from coursekeep import sync as ms
    folder = tmp_path / "LZSCC.323 Deep Learning"
    state = {"7:1:/a.pdf": {"path": "x"}, "7:2:/b.pdf": {"path": "y", "status": "pending"}, "8:1:/c.pdf": {"path": "z"}}
    rows = ms.course_rows(state, {"7": folder}, [{"folder": folder, "entries": [1]}])
    assert rows == [("LZSCC.323 Deep Learning", 1, 1)]


def test_setup_asks_for_moodle_and_folder_and_saves_them(tmp_path, monkeypatch):
    import json
    from coursekeep import sync as ms
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(ms, "CONFIG_PATH", tmp_path / "home" / "coursekeep.config.json")
    monkeypatch.setattr(ms, "TOKEN_PATH", tmp_path / "home" / ".coursekeep_token")
    (tmp_path / "home").mkdir()
    ms.TOKEN_PATH.write_text("t\n")
    answers = iter(["moodle.example.ac.uk", str(tmp_path / "Uni"), "y", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    ms.cmd_setup(ms.base_config())
    cfg = json.loads(ms.CONFIG_PATH.read_text())
    assert cfg["site_url"] == "https://moodle.example.ac.uk"
    assert cfg["dest_root"] == str((tmp_path / "Uni").resolve()) and (tmp_path / "Uni").is_dir()
    assert oct(ms.CONFIG_PATH.stat().st_mode & 0o777) == "0o600"
