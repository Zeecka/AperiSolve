"""An analysis job cannot outgrow its disk budget (decompression bombs)."""

import json
import shutil
import time
from pathlib import Path
from typing import ClassVar

import pytest

from aperisolve.analyzers import base_analyzer
from aperisolve.analyzers.base_analyzer import DiskBudgetExceededError, SubprocessAnalyzer

BUDGET = 1_000_000
# Two files that only together exceed the budget.
OVER_BUDGET = f"head -c {BUDGET // 2} /dev/zero > a; head -c {BUDGET // 2 + 10} /dev/zero > b"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="sh not installed")


@pytest.fixture(autouse=True)
def _small_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_analyzer, "MAX_JOB_DISK", BUDGET)
    monkeypatch.setattr(base_analyzer, "MAX_JOB_FILES", 20)
    monkeypatch.setattr(base_analyzer, "DISK_POLL_INTERVAL", 0.05)


def _analyzer(tmp_path: Path) -> SubprocessAnalyzer:
    return SubprocessAnalyzer(tmp_path / "img.png", tmp_path)


def test_oversized_output_is_killed_before_the_timeout(tmp_path: Path) -> None:
    """A tool that writes past the budget then idles is stopped by the poll."""
    start = time.monotonic()
    with pytest.raises(DiskBudgetExceededError):
        _analyzer(tmp_path).run_command(
            ["sh", "-c", f"{OVER_BUDGET}; sleep 30"],
            cwd=tmp_path,
        )
    assert time.monotonic() - start < 10


def test_too_many_files_is_killed(tmp_path: Path) -> None:
    """Inode exhaustion (many empty files) is bounded too."""
    with pytest.raises(DiskBudgetExceededError):
        _analyzer(tmp_path).run_command(
            ["sh", "-c", "for i in $(seq 1 50); do : > f$i; done; sleep 30"],
            cwd=tmp_path,
        )


def test_kill_reaches_the_tools_children(tmp_path: Path) -> None:
    """Binwalk delegates to unzip: the helper must die with the tool."""
    # A new file per round: one growing file would stop at the per-file cap.
    script = (
        "(i=0; while :; do i=$((i+1)); head -c 100000 /dev/zero > g$i; sleep 0.02; done) & sleep 30"
    )
    with pytest.raises(DiskBudgetExceededError):
        _analyzer(tmp_path).run_command(["sh", "-c", script], cwd=tmp_path)
    written = len(list(tmp_path.iterdir()))
    time.sleep(0.5)
    assert len(list(tmp_path.iterdir())) == written


def test_output_written_after_the_last_poll_still_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tool that finishes between two polls is checked once more on exit."""
    monkeypatch.setattr(base_analyzer, "DISK_POLL_INTERVAL", 60)
    with pytest.raises(DiskBudgetExceededError):
        _analyzer(tmp_path).run_command(
            [
                "sh",
                "-c",
                f"head -c {BUDGET // 2} /dev/zero > a; head -c {BUDGET // 2 + 10} /dev/zero > b",
            ],
            cwd=tmp_path,
        )


@pytest.mark.skipif(shutil.which("prlimit") is None, reason="prlimit not installed")
def test_single_file_is_capped_at_the_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RLIMIT_FSIZE stops one file at the budget even between two polls."""
    monkeypatch.setattr(base_analyzer, "DISK_POLL_INTERVAL", 60)
    monkeypatch.setattr(base_analyzer, "MAX_JOB_DISK", 10 * BUDGET)
    with pytest.raises(DiskBudgetExceededError):
        _analyzer(tmp_path).run_command(
            ["sh", "-c", f"head -c {20 * BUDGET} /dev/zero > big"],
            cwd=tmp_path,
        )
    assert (tmp_path / "big").stat().st_size == 10 * BUDGET + 1


def test_normal_output_is_untouched(tmp_path: Path) -> None:
    """Output under the budget is returned as before."""
    result = _analyzer(tmp_path).run_command(
        ["sh", "-c", f"head -c {BUDGET // 2} /dev/zero > a; echo ok"],
        cwd=tmp_path,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


class _BombAnalyzer(SubprocessAnalyzer):
    name = "bomb"
    has_archive = True
    register = False
    cmd: ClassVar[list[str]] = ["sh", "-c", f"head -c {2 * BUDGET} /dev/zero > bomb/x; sleep 30"]


def test_analyze_records_the_error_and_discards_the_extraction(tmp_path: Path) -> None:
    """The job carries on: error in results.json, extracted files removed."""
    _BombAnalyzer(tmp_path / "img.png", tmp_path).analyze()

    results = json.loads((tmp_path / "results.json").read_text())
    assert results["bomb"]["status"] == "error"
    assert "disk budget" in results["bomb"]["error"]
    assert not (tmp_path / "bomb").exists()
    assert not (tmp_path / "bomb.7z").exists()
