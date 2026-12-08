"""Binwalk Analyzer for Image Submissions."""

from pathlib import Path

from .base_analyzer import SubprocessAnalyzer

# Debian's python3 owns the binwalk package (/usr/bin/binwalk's shebang).
SYSTEM_PYTHON = "/usr/bin/python3"
SANDBOX = Path(__file__).with_name("binwalk_sandbox.py")


class BinwalkAnalyzer(SubprocessAnalyzer):
    """Analyzer for binwalk."""

    name = "binwalk"
    has_archive = True
    display_order = 50
    # --matryoshka re-scans everything it extracts, ~0.4 s per MiB: a ~100 KB
    # xz that inflates to 700 MB held a worker for ~290 s. Over this budget
    # binwalk is stopped and reported as a normal analyzer error (worst case
    # ~26 s of scan below it).
    max_job_disk = 64 * 2**20

    def __init__(self, input_img: Path, output_dir: Path) -> None:
        """Initialize the binwalk analyzer."""
        super().__init__(input_img, output_dir)
        # Bounded extraction: untrusted input can be a decompression bomb, so
        # cap recursion depth, file count and per-file size. The container
        # runs as a non-root user (aperisolve, uid 10001), so binwalk no
        # longer needs --run-as=root to extract. binwalk runs through
        # binwalk_sandbox.py, which deletes every extracted symlink after each
        # extractor so no later carve is written outside the job folder.
        self.cmd = [
            SYSTEM_PYTHON,
            "-I",  # keep the cwd and the script's folder (binwalk.py) off sys.path
            str(SANDBOX),
            "--matryoshka",
            "--depth=2",
            "--count=100",
            "--size=10485760",
            "-e",
            self.img,
        ]
        self.make_folder = False  # Binwalk already create its own folder

    def get_extracted_dir(self) -> Path:
        """Return the binwalk extraction directory."""
        return self.output_dir / f"_{self.input_img.name}.extracted"

    def is_error(self, returncode: int, stdout: str, stderr: str, *, zip_exist: bool) -> bool:
        """Check whether binwalk execution failed."""
        _ = returncode, stdout
        return len(stderr) > 0 and not zip_exist
