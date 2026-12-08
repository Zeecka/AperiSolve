"""binwalk's re-scan of its own output must stay bounded (decompression bombs).

A ~100 KB xz/gzip inflates to ~700 MB; ``--matryoshka`` then re-scans all of it
for ~290 s, holding a worker. binwalk gets a much smaller disk budget than the
1 GiB default, so the bomb is killed as soon as it is extracted and reported as
a normal analyzer error (no Sentry noise, the job carries on).
"""

import json
import shutil
import time
from pathlib import Path

import pytest

from aperisolve.analyzers import base_analyzer
from aperisolve.analyzers.binwalk import BinwalkAnalyzer

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="sh not installed")

# Small enough to stay quick, big enough to be over any sane binwalk budget.
BOMB_MIB = 100
BOMB = "_img.png.extracted/0"


def test_extraction_bomb_ends_as_an_analyzer_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over-budget extraction is stopped long before the subprocess timeout."""
    monkeypatch.setattr(base_analyzer, "SUBPROCESS_TIMEOUT", 20)
    monkeypatch.setattr(base_analyzer, "DISK_POLL_INTERVAL", 0.05)
    analyzer = BinwalkAnalyzer(tmp_path / "img.png", tmp_path)
    # Stands in for binwalk: extract a big file, then "re-scan" it forever.
    analyzer.cmd = [
        "sh",
        "-c",
        f"mkdir -p _img.png.extracted; head -c {BOMB_MIB * 2**20} /dev/zero > {BOMB}; sleep 60",
    ]

    start = time.monotonic()
    analyzer.analyze()  # a timeout would raise here: that is the bug

    assert time.monotonic() - start < 15
    result = json.loads((tmp_path / "results.json").read_text())["binwalk"]
    assert result["status"] == "error"
    assert "disk budget" in result["error"]
    assert not (tmp_path / "_img.png.extracted").exists()
