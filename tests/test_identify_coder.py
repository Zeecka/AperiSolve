"""GraphicsMagick ``identify`` must never pick its own coder (ZEL-599 round 5).

GM chooses a coder from the file's magic bytes. Its SVG coder fetches every
``<image href="http://...">`` from the worker, so an SVG upload was a blind
SSRF into the backend network (rq-dashboard included). Narrowing ``accepts``
alone is not enough: DEL bytes make libmagic call the SVG ``octet-stream``,
the ``.png`` name then tags it ``png``, and GM still reads it as SVG.
"""

import io
from pathlib import Path

import pytest
from PIL import Image

from aperisolve.analyzers.identify import IdentifyAnalyzer
from aperisolve.analyzers.registry import get_analyzers

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
    b' width="10" height="10"><image xlink:href="http://sink:9/x" width="10" height="10"/></svg>'
)


def test_svg_disguised_as_png_is_pinned_to_png_coder(tmp_path: Path) -> None:
    """The polyglot is tagged png, so identify runs, but GM is forced to PNG."""
    img = tmp_path / "x.png"
    img.write_bytes(b'<?xml version="1.0"?>\n<!--' + b"\x7f" * 64 + b"-->\n" + SVG)
    analyzer = IdentifyAnalyzer(img, tmp_path / "out")
    assert analyzer.cmd == ["identify", "-verbose", "PNG:../x.png"]


def test_real_jpeg_uses_jpeg_coder(tmp_path: Path) -> None:
    """A genuine raster upload keeps working, under its own coder."""
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, format="JPEG")
    img = tmp_path / "x.jpg"
    img.write_bytes(buf.getvalue())
    assert IdentifyAnalyzer(img, tmp_path / "out").cmd[-1] == "JPEG:../x.jpg"


def test_plain_svg_never_reaches_identify(tmp_path: Path) -> None:
    """An SVG is kind ``image`` but carries no raster tag: identify is gated out."""
    names = {cls.name for cls in get_analyzers(deep=True, tags=frozenset({"image"}))}
    assert "identify" not in names
    img = tmp_path / "x.svg"
    img.write_bytes(SVG)
    with pytest.raises(ValueError, match="identify only reads"):
        IdentifyAnalyzer(img, tmp_path / "out")
