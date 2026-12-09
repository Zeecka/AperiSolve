"""OpenStego Analyzer for Image Submissions."""

from pathlib import Path

from .base_analyzer import SubprocessAnalyzer

# The jar is called directly, not through the Debian `openstego` wrapper: the
# wrapper runs `java ... -jar openstego.jar $*` unquoted, which re-splits the
# argv, so a password such as "x -xf ../../a.py" became extra CLI options.
OPENSTEGO_JAR = "/usr/share/openstego/lib/openstego.jar"
# Without -xf, OpenStego writes to <-xd>/<filename stored in the image>,
# unsanitised: a stored name like "../../tmp/.config/binwalk/plugins/x.py"
# escapes the extraction dir (GHSA-r825-jq67-xr2r). A fixed name closes that.
EXTRACTED_NAME = "extracted.bin"


class OpenStegoAnalyzer(SubprocessAnalyzer):
    """Analyzer for openstego."""

    name = "openstego"
    has_archive = True
    needs_password = True
    display_order = 140
    max_attempts = 2  # build_cmd cycles AES128 then AES256
    accepts = frozenset({"image"})
    # A real extraction takes < 1 s (0.84 s for a 110 KB payload in a 2 MB
    # PNG), but a PNG of ~240 000 empty chunks keeps Java ImageIO busy for
    # the whole SUBPROCESS_TIMEOUT: three uploads would hold every worker.
    timeout = 30

    def __init__(self, input_img: Path, output_dir: Path) -> None:
        """Initialize the OpenStego analyzer."""
        super().__init__(input_img, output_dir)
        self.algo = 0

    def build_cmd(self, password: str | None = None) -> list[str]:
        """Return an OpenStego extraction command for the current algorithm."""
        if password is None:
            password = ""

        algorithms = ["AES128", "AES256"]
        algo = algorithms[self.algo]
        self.algo += 1
        cmd = ["java", "-Xmx1024m", "-jar", OPENSTEGO_JAR, "extract"]
        cmd += ["-a", "randomlsb", "--cryptalgo", algo, "-sf", self.img]
        cmd += ["-xd", str(self.get_extracted_dir()), "-xf", EXTRACTED_NAME, "-p", password]
        return cmd

    def is_error(self, returncode: int, stdout: str, stderr: str, *, zip_exist: bool) -> bool:
        """Check if the result is an error."""
        _ = returncode, stdout
        return not zip_exist and "Extracted file: " not in stderr

    def process_output(self, stdout: str, stderr: str) -> str | list[str] | dict[str, str]:
        """Process the stdout/stderr."""
        _ = stdout
        return stderr

    def process_error(self, stdout: str, stderr: str) -> str:
        """Process the stderr."""
        _ = stdout
        if "OpenStego is a steganography application" in stderr:
            return "OpenStego needs a password to work."
        return stderr
