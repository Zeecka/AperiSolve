"""Identify Analyzer for Image Submissions."""

from pathlib import Path

from aperisolve.filetype import detect_file_type

from .base_analyzer import SubprocessAnalyzer

# Detected raster tag -> GraphicsMagick coder. GM picks its coder from the
# file's magic bytes, so an SVG padded to look binary but named ``.png`` is
# tagged ``png`` here yet rendered by GM's SVG coder, which fetches every
# ``<image href="http://...">`` from the worker (SSRF). The explicit
# ``CODER:`` prefix pins GM to the raster coder the upload was detected as.
_GM_CODERS = {
    "png": "PNG",
    "jpeg": "JPEG",
    "gif": "GIF",
    "bmp": "BMP",
    "webp": "WEBP",
    "tiff": "TIFF",
}


class IdentifyAnalyzer(SubprocessAnalyzer):
    """Analyzer for GraphicMagick identify command."""

    name = "identify"
    display_order = 100
    accepts = frozenset(_GM_CODERS)

    def __init__(self, input_img: Path, output_dir: Path) -> None:
        """Initialize the identify analyzer."""
        super().__init__(input_img, output_dir)
        tags = detect_file_type(input_img).tags
        coder = next((_GM_CODERS[t] for t in sorted(tags) if t in _GM_CODERS), None)
        if coder is None:
            msg = "identify only reads PNG, JPEG, GIF, BMP, WebP and TIFF files"
            raise ValueError(msg)
        self.cmd = ["identify", "-verbose", f"{coder}:{self.img}"]

    def process_output(self, stdout: str, stderr: str) -> str | list[str]:
        """Process the stdout into a list of lines."""
        _ = stderr
        return [line for line in stdout.split("\n") if line.strip()]
