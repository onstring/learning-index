from __future__ import annotations

from pathlib import Path

import pytest

from hnlearn import __main__ as cli
from hnlearn.showhn import cli as showhn_cli


def test_showhn_stages_are_registered() -> None:
    for name in ("candidates", "points", "check", "classify", "describe", "assemble", "site"):
        assert cli.STAGES[f"showhn-{name}"] is showhn_cli.STAGES[f"showhn-{name}"]


def test_site_stage_reports_missing_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert cli.main(["showhn-site", "--out", str(tmp_path / "out")]) == 1
    assert "showhn-assemble" in capsys.readouterr().err


def test_check_stage_with_nothing_selected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert cli.main(["showhn-check", "--recheck"]) == 0
    assert "live=0" in capsys.readouterr().out
