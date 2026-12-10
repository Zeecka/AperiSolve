"""An OLE header that overflows foremost's FAT heap buffer never reaches foremost.

foremost 1.5.7 overflows when num_extra_FAT_blocks exceeds num_FAT_blocks.
"""

import struct
from pathlib import Path

import pytest

from aperisolve.analyzers.foremost import OLE_MAGIC, ForemostAnalyzer, has_overflowing_ole_header


def ole_header(num_fat: int, next_fat: int, num_extra: int) -> bytes:
    """Build a 512-byte OLE header with the three fields foremost trusts."""
    h = bytearray(512)
    h[: len(OLE_MAGIC)] = OLE_MAGIC
    struct.pack_into("<i", h, 44, num_fat)
    struct.pack_into("<ii", h, 68, next_fat, num_extra)
    return bytes(h)


@pytest.mark.parametrize(
    ("data", "unsafe"),
    [
        (ole_header(1, 1, 2), True),  # one extra block more than allocated
        (ole_header(1, 1, 100), True),
        (b"\x89PNG" + bytes(1000) + ole_header(1, 1, 2), True),  # carved mid-file
        (ole_header(1, 1, 1), False),  # fits exactly
        (ole_header(100, 1, 100), False),
        (ole_header(1, -2, 100), False),  # no extra FAT chain, no copy loop
        (ole_header(1, 1, 1) + ole_header(1, 1, 2), True),  # second header counts
        (OLE_MAGIC + bytes(40), True),  # header cut by EOF
        (b"\x89PNG" + bytes(1000), False),
    ],
)
def test_overflowing_ole_header_detection(*, data: bytes, unsafe: bool) -> None:
    """The guard flags exactly the headers that overflow foremost's FAT buffer."""
    assert has_overflowing_ole_header(data) is unsafe


def test_foremost_never_runs_on_an_overflowing_ole_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The analyzer reports an error instead of handing the file to foremost."""
    img = tmp_path / "a.doc"
    img.write_bytes(ole_header(1, 1, 2))

    def no_run(*_: object, **__: object) -> None:
        pytest.fail("foremost ran on an overflowing OLE header")

    monkeypatch.setattr(ForemostAnalyzer, "run_command", no_run)
    result = ForemostAnalyzer(img, tmp_path).get_results()
    assert result["status"] == "error"
