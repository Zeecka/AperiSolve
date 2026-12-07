"""Bits Decomposer Analyzer for Image Submissions."""

import json
import sys
from pathlib import Path
from typing import Any, cast

import numpy as np
from PIL import Image

from .base_analyzer import SubprocessAnalyzer, python_subprocess_error
from .pil_utils import PALETTE_NOTE, load_image_array

RGB_CHANNEL_THRESHOLD = 3
GRAYSCALE_DIMENSIONS = 2


class DecomposerAnalyzer(SubprocessAnalyzer):
    """Analyzer for bits decomposer."""

    name = "decomposer"
    display_order = 10
    accepts = frozenset({"image"})

    def get_results(self, password: str | None = None) -> dict[str, Any]:
        """Run the decomposition in a subprocess: same timeout + env scrub as the C tools."""
        _ = password
        cmd = [
            sys.executable,
            "-I",  # keep the cwd (output_dir) off sys.path
            "-m",
            "aperisolve.analyzers.decomposer",
            str(self.input_img),
            str(self.output_dir),
        ]
        data = self.run_command(cmd, cwd=self.output_dir)
        if data.returncode != 0:
            return {
                "status": "error",
                "error": python_subprocess_error(data.stderr, "decomposer failed"),
            }
        try:
            return cast("dict[str, Any]", json.loads(data.stdout))
        except json.JSONDecodeError:
            return {"status": "error", "error": "decomposer produced invalid output"}

    def _decompose(self) -> dict[str, Any]:
        """Bits-decomposition logic; invoked in-process by the subprocess entry point below."""
        loaded = load_image_array(self.input_img)
        if loaded.error is not None or loaded.array is None:
            return loaded.error or {"status": "error", "error": "Image could not be loaded."}
        converted = loaded.converted
        img_np = loaded.array

        # Handle grayscale, RGB, RGBA, etc.
        channels = 1 if len(img_np.shape) == GRAYSCALE_DIMENSIONS else img_np.shape[2]

        channel_names = ["Red", "Green", "Blue", "Alpha"] if channels > 1 else ["Grayscale"]

        image_json = {}

        # Add Superimposed RGB bit planes
        if channels >= RGB_CHANNEL_THRESHOLD:
            superimposed_json = []
            for bit in range(8):
                bit_mask = 1 << bit
                rgb_planes = [((img_np[..., c] & bit_mask) >> bit) * 255 for c in range(3)]
                rgb_image = np.stack(rgb_planes, axis=-1).astype(np.uint8)
                rgb_img = Image.fromarray(rgb_image, mode="RGB")
                img_name = f"superimposed_bit_{bit}.png"
                out_path = self.output_dir / img_name
                dl_path = Path(self.output_dir.name) / img_name
                superimposed_json.append("/image/" + str(dl_path))
                rgb_img.save(out_path)

            image_json["Superimposed"] = superimposed_json

        # Process individual channels
        for c in range(channels):
            channel_data = img_np[..., c] if channels > 1 else img_np
            channel_label = channel_names[c]
            channel_json = []
            for bit in range(8):
                bit_mask = 1 << bit
                bit_plane = ((channel_data & bit_mask) >> bit) * 255
                bit_img = Image.fromarray(bit_plane.astype(np.uint8), mode="L")
                img_name = f"{channel_label}_bit_{bit}.png"
                out_path = self.output_dir / img_name
                dl_path = Path(self.output_dir.name) / img_name
                channel_json.append("/image/" + str(dl_path))
                bit_img.save(out_path)
            image_json[channel_label] = channel_json

        output = {
            "status": "ok",
            "images": image_json,
        }
        if converted:
            output["note"] = PALETTE_NOTE

        return output


def _main() -> None:
    """Entry point: ``python -m aperisolve.analyzers.decomposer <img> <out>``.

    Prints the decomposition result as JSON on stdout for the parent
    ``get_results`` to parse; writes the bit-plane PNGs into ``<out>``.
    """
    analyzer = DecomposerAnalyzer(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps(analyzer._decompose()))  # noqa: SLF001, T201


if __name__ == "__main__":
    _main()
