"""An analyzer subprocess must not inherit the worker's secrets (ZEL-442)."""

import shutil
from pathlib import Path

import pytest

from aperisolve.analyzers.base_analyzer import SubprocessAnalyzer
from aperisolve.filetype import _mime_from_file_cmd


@pytest.mark.skipif(shutil.which("env") is None, reason="env binary not installed")
def test_subprocess_does_not_see_worker_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A secret set in the worker's own environment must not reach a child."""
    monkeypatch.setenv("DB_URI", "postgresql://aperiuser:supersecret@postgres:5432/aperisolve")
    monkeypatch.setenv("REDIS_URL", "redis://:supersecret@redis:6379/0")

    analyzer = SubprocessAnalyzer(tmp_path / "img.png", tmp_path)
    result = analyzer.run_command(["env"])

    assert "DB_URI" not in result.stdout
    assert "REDIS_URL" not in result.stdout
    assert "supersecret" not in result.stdout


@pytest.mark.skipif(shutil.which("env") is None, reason="env binary not installed")
def test_subprocess_env_is_the_fixed_minimal_set(tmp_path: Path) -> None:
    """Only PATH, HOME and LANG reach the subprocess -- nothing ambient."""
    analyzer = SubprocessAnalyzer(tmp_path / "img.png", tmp_path)
    result = analyzer.run_command(["env"])

    seen = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    assert set(seen) == {"PATH", "HOME", "LANG"}
    assert seen["LANG"] == "C.UTF-8"


@pytest.mark.skipif(shutil.which("sh") is None, reason="sh not installed")
def test_each_subprocess_gets_a_fresh_empty_home(tmp_path: Path) -> None:
    """A file one tool drops in HOME (~/.ExifTool_config) is never seen by the next."""
    analyzer = SubprocessAnalyzer(tmp_path / "img.png", tmp_path)
    first = analyzer.run_command(["sh", "-c", 'touch "$HOME/.ExifTool_config"; echo "$HOME"'])
    second = analyzer.run_command(["sh", "-c", 'ls -A "$HOME"; echo "$HOME"'])

    home1 = first.stdout.strip()
    assert home1 != "/tmp"  # noqa: S108 -- the old shared HOME
    assert second.stdout.splitlines() == [second.stdout.strip()]  # ls printed nothing
    assert second.stdout.strip() != home1
    assert not Path(home1).exists()


@pytest.mark.skipif(shutil.which("file") is None, reason="file not installed")
def test_filetype_probe_ignores_magic_in_worker_home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker's HOME is the shared /tmp: a planted ~/.magic must not re-type uploads."""
    png = Path(__file__).parent / "fixtures" / "zsteg_lsb.png"
    home = tmp_path / "home"
    home.mkdir()
    (home / ".magic").write_text("0\tstring\t\\x89PNG\tplanted\n!:mime\tapplication/pdf\n")
    monkeypatch.setenv("HOME", str(home))

    assert _mime_from_file_cmd(png) == "image/png"
