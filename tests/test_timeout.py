"""A per-analyzer timeout stops a stalled tool long before SUBPROCESS_TIMEOUT.

OpenStego spends the whole 300 s SUBPROCESS_TIMEOUT on a PNG of ~240 000
empty chunks; three such uploads held every prod worker.
"""

import shutil
import time
from pathlib import Path
from typing import ClassVar

import pytest

from aperisolve.analyzers.base_analyzer import SubprocessAnalyzer
from aperisolve.analyzers.foremost import ForemostAnalyzer
from aperisolve.analyzers.openstego import OpenStegoAnalyzer
from aperisolve.config import SUBPROCESS_TIMEOUT


class _Short(SubprocessAnalyzer):
    register: ClassVar[bool] = False
    timeout = 1


@pytest.mark.skipif(shutil.which("sleep") is None, reason="sleep not installed")
def test_analyzer_timeout_kills_the_tool(tmp_path: Path) -> None:
    """The tighter class timeout wins over SUBPROCESS_TIMEOUT."""
    start = time.monotonic()
    with pytest.raises(TimeoutError, match="after 1s"):
        _Short(tmp_path / "img.png", tmp_path).run_command(["sleep", "30"])
    assert time.monotonic() - start < 10


@pytest.mark.parametrize("analyzer", [OpenStegoAnalyzer, ForemostAnalyzer])
def test_stallable_tool_is_bounded_well_below_subprocess_timeout(
    analyzer: type[SubprocessAnalyzer],
) -> None:
    """Real runs take seconds; the bound must stay far below the job clock."""
    assert analyzer.timeout is not None
    assert analyzer.timeout <= 30 < SUBPROCESS_TIMEOUT
