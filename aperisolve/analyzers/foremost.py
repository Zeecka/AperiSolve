"""Foremost Analyzer for Image Submissions."""

import struct
from pathlib import Path
from typing import Any

from .base_analyzer import SubprocessAnalyzer

FOREMOST_ERROR_THRESHOLD = 60
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(8)  # foremost's OLE needle
OLE_HEADER_SIZE = 76


def has_overflowing_ole_header(data: bytes) -> bool:
    """Return True if an OLE header anywhere in data overflows foremost's FAT buffer.

    foremost 1.5.7 (extract_ole) mallocs 512 * (num_FAT_blocks + 1) bytes for the
    FAT, then, when FAT_next_block > 0, copies 436 + 508 * num_extra_FAT_blocks + 4
    bytes into it: both counts are capped at 100, so it overflows the heap exactly
    when num_extra_FAT_blocks > num_FAT_blocks. foremost carves at any offset, so
    every occurrence counts; a header cut by EOF is treated as unsafe.
    """
    i = data.find(OLE_MAGIC)
    while i != -1:
        if len(data) - i < OLE_HEADER_SIZE:
            return True
        (num_fat,) = struct.unpack_from("<i", data, i + 44)
        next_fat, num_extra = struct.unpack_from("<ii", data, i + 68)
        if next_fat > 0 and num_extra > num_fat:
            return True
        i = data.find(OLE_MAGIC, i + 1)
    return False


class ForemostAnalyzer(SubprocessAnalyzer):
    """Analyzer for foremost."""

    name = "foremost"
    has_archive = True
    display_order = 60
    # A 3 MB upload packed with ~29 000 carvable headers takes 4.5 s, but a
    # RAR block with HEAD_SIZE = PACK_SIZE = 0 spins foremost's RAR carver
    # forever (and it ignores SIGTERM): one 400 B upload held a worker 300 s.
    timeout = 30

    def __init__(self, input_img: Path, output_dir: Path) -> None:
        """Initialize the foremost analyzer."""
        super().__init__(input_img, output_dir)
        self.cmd = ["foremost", "-o", str(self.get_extracted_dir()), "-i", self.img]

    def get_results(self, password: str | None = None) -> dict[str, Any]:
        """Refuse uploads that would corrupt foremost's heap, else run it."""
        if has_overflowing_ole_header(self.input_img.read_bytes()):
            return {"status": "error", "error": "Malformed OLE header, foremost skipped."}
        return super().get_results(password)

    def is_error(self, returncode: int, stdout: str, stderr: str, *, zip_exist: bool) -> bool:
        """Check if the result is an error."""
        _ = stdout, returncode, zip_exist
        return len(stderr) > FOREMOST_ERROR_THRESHOLD

    def process_output(self, stdout: str, stderr: str) -> str | list[str] | dict[str, str]:
        """Process the stdout/stderr."""
        _ = stdout
        if "Processing" in stderr and "|*|" in stderr:
            return stderr.strip().replace("\n", "")
        return []
