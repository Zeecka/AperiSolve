"""Base Analyzer class for image analysis tools."""

import asyncio
import contextlib
import fcntl
import json
import os
import signal
import tempfile
import threading
from abc import ABC
from pathlib import Path
from shutil import rmtree, which
from subprocess import CompletedProcess
from typing import Any, ClassVar, overload

from aperisolve.config import MAX_JOB_DISK, MAX_JOB_FILES, SUBPROCESS_TIMEOUT

from .binwalk_sandbox import purge_symlinks

_thread_lock = threading.Lock()

# Seconds between two measurements of a job's result folder while a tool runs.
DISK_POLL_INTERVAL = 0.5

# util-linux prlimit caps every file a tool writes just past the job budget
# (RLIMIT_FSIZE, inherited by its children), so a single file cannot outrun
# the polling below. Absent outside Linux; the poll still bounds the job.
_PRLIMIT = which("prlimit")


class DiskBudgetExceededError(OSError):
    """An analysis job outgrew MAX_JOB_DISK or MAX_JOB_FILES."""


def job_disk_usage(path: Path) -> tuple[int, int]:
    """Return (apparent bytes, entries) under ``path``, tolerating concurrent deletes."""
    size = entries = 0
    for root, dirs, files in path.walk():
        entries += len(dirs) + len(files)
        for name in files:
            with contextlib.suppress(OSError):
                size += (root / name).lstat().st_size
    return size, entries


def check_disk_budget(path: Path, limit: int | None = None) -> None:
    """Raise DiskBudgetExceededError when ``path`` is over the job budget."""
    limit = min(limit or MAX_JOB_DISK, MAX_JOB_DISK)
    size, entries = job_disk_usage(path)
    if size > limit or entries > MAX_JOB_FILES:
        msg = (
            f"Analysis output exceeded the disk budget "
            f"({limit // 2**20} MiB / {MAX_JOB_FILES} files); output discarded"
        )
        raise DiskBudgetExceededError(msg)


def remove_tree(path: Path) -> None:
    """Delete an extracted tree, whatever modes and depth the upload gave it.

    A plain rmtree stops on a directory extracted without its read bit (tar
    mode 0111) and leaves the tree, symlinks included, in the results volume,
    where a later job can read through them. ``purge_symlinks`` drops every
    link and makes every directory 0700 first, past PATH_MAX too.
    """
    purge_symlinks(path)
    if path.exists():
        rmtree(path)


# Every analyzer subprocess gets this environment, not the worker's own:
# a popped C tool (binwalk, jpseek, ...) must not inherit DB_URI, REDIS_URL,
# SENTRY_DSN or anything else the worker process holds. PATH is carried over
# (it is not a secret, and analyzers resolve it to find their binaries);
# LANG is fixed rather than inherited so tools behave the same regardless of
# what the worker's own environment happens to contain. HOME is added per
# call by run_command: a fresh empty directory, never a shared one, because
# tools load code and config from HOME (~/.ExifTool_config is Perl run by
# every exiftool, binwalk plugins, matplotlibrc backends), so one job's
# write into a shared HOME would run in every later job on that worker.
SUBPROCESS_ENV = {
    "PATH": os.environ.get(
        "PATH",
        "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    ),
    "LANG": "C.UTF-8",
}

# Bytes kept from each of a subprocess's stdout/stderr. Output beyond this is
# drained (so the child never blocks on a full pipe) but discarded, keeping
# adversarial tool output from ballooning memory and results.json.
MAX_CAPTURED_OUTPUT = 1_000_000


def python_subprocess_error(stderr: str, fallback: str) -> str:
    """User-facing error for a crashed ``python -m aperisolve.analyzers.*`` child.

    An uncaught exception leaves a full traceback on stderr (source paths,
    venv layout) that would be stored in results.json and rendered on the
    result page. Only its last line — ``ExceptionType: message`` — is kept.
    """
    lines = [line for line in stderr.splitlines() if line.strip()]
    return lines[-1].strip() if lines else fallback


async def _read_capped(stream: asyncio.StreamReader) -> str:
    """Drain ``stream``, keeping at most MAX_CAPTURED_OUTPUT bytes."""
    chunks: list[bytes] = []
    total = 0
    truncated = False
    while chunk := await stream.read(65536):
        take = chunk[: max(0, MAX_CAPTURED_OUTPUT - total)]
        if take:
            chunks.append(take)
            total += len(take)
        if len(take) < len(chunk):
            truncated = True
    text = b"".join(chunks).decode("utf-8", errors="replace")
    if truncated:
        text += "\n[output truncated]"
    return text


async def _watch_disk(path: Path, limit: int | None) -> None:
    """Raise DiskBudgetExceededError as soon as ``path`` is over budget."""
    while True:
        await asyncio.sleep(DISK_POLL_INTERVAL)
        check_disk_budget(path, limit)


# All concrete analyzer classes, registered automatically on class creation.
# Use aperisolve.analyzers.registry to consume this (it imports every module).
REGISTRY: list[type["SubprocessAnalyzer"]] = []


class SubprocessAnalyzer(ABC):
    """Analyzer that runs a subprocess command.

    Subclasses declare their behavior with class attributes; creating the class
    is enough to register it — no other file needs to change:

    - ``name``: tool name, used as the ``results.json`` key and download URL.
    - ``has_archive``: the tool extracts files zipped into ``<name>.7z``.
    - ``needs_password``: the tool receives the submission password.
    - ``deep_only``: only run when the user requests a deep analysis.
    - ``display_order``: frontend rendering position (lower renders first).
    - ``max_job_disk``: tighter disk budget in bytes than MAX_JOB_DISK, for tools
      whose cost grows with what they write (binwalk re-scans its own output).
    - ``timeout``: tighter wall clock in seconds than SUBPROCESS_TIMEOUT, for
      tools that are fast on real images but can be stalled by a crafted one.
    - ``register``: opt-out flag for templates/abstract intermediates.
    - ``accepts``: file-type gate — empty runs on any file; else runs iff
      ``accepts & detected.tags`` is non-empty (see ``aperisolve.filetype``).
    """

    name: ClassVar[str]
    has_archive: ClassVar[bool] = False
    needs_password: ClassVar[bool] = False
    deep_only: ClassVar[bool] = False
    display_order: ClassVar[int] = 1000
    max_job_disk: ClassVar[int | None] = None
    timeout: ClassVar[int | None] = None
    register: ClassVar[bool] = True
    # Tools with several command variants (e.g. OpenStego's two crypt
    # algorithms) set this >1; ``analyze`` re-runs ``get_results`` while the
    # previous attempt errored, and ``build_cmd`` supplies the next variant.
    max_attempts: ClassVar[int] = 1
    # File-type gate. Empty = file-agnostic (runs on ANY upload). Otherwise runs
    # iff (accepts & detected.tags) is non-empty. See aperisolve/filetype.py.
    accepts: ClassVar[frozenset[str]] = frozenset()

    input_img: Path
    output_dir: Path
    cmd: list[str] | None = None
    img: str
    make_folder: bool = True

    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: ANN401
        """Register concrete analyzer subclasses declaring a ``name``."""
        super().__init_subclass__(**kwargs)
        if cls.register and getattr(cls, "name", None):
            REGISTRY.append(cls)

    def __init__(self, input_img: Path, output_dir: Path) -> None:
        """Initialize analyzer execution context."""
        self.input_img = input_img
        self.img = f"../{self.input_img.name}"
        self.output_dir = output_dir

    @classmethod
    def execute(cls, input_img: Path, output_dir: Path, password: str | None = None) -> None:
        """Instantiate and run this analyzer, applying the password if supported."""
        analyzer = cls(input_img, output_dir)
        if cls.needs_password and password:
            analyzer.analyze(password)
        else:
            analyzer.analyze()

    def run_command(
        self,
        cmd: list[str],
        cwd: Path | None = None,
    ) -> CompletedProcess[str]:
        """Run a subprocess command."""
        timeout = min(self.timeout or SUBPROCESS_TIMEOUT, SUBPROCESS_TIMEOUT)

        async def _run(home: str) -> CompletedProcess[str]:
            # One byte over the budget, so a file stopped by the cap still
            # trips check_disk_budget instead of sitting exactly at the limit.
            # --core=0: a crashing parser must not drop a core dump in the job.
            disk = min(self.max_job_disk or MAX_JOB_DISK, MAX_JOB_DISK)
            limit = [_PRLIMIT, f"--fsize={disk + 1}", "--core=0", "--"] if _PRLIMIT else []
            process = await asyncio.create_subprocess_exec(
                *limit,
                *cmd,
                cwd=str(cwd) if cwd is not None else None,
                env={**SUBPROCESS_ENV, "HOME": home},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # Own process group, so a kill also reaches the helpers a tool
                # spawns (binwalk -> unzip), which would otherwise keep writing.
                start_new_session=True,
            )
            if process.stdout is None or process.stderr is None:
                msg = "Subprocess pipes were not created"
                raise RuntimeError(msg)
            work = asyncio.ensure_future(
                asyncio.gather(
                    _read_capped(process.stdout),
                    _read_capped(process.stderr),
                    process.wait(),
                ),
            )
            watch = asyncio.ensure_future(_watch_disk(self.output_dir, self.max_job_disk))
            done, _ = await asyncio.wait(
                {work, watch},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            watch.cancel()
            if work not in done:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                work.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await work
                await process.wait()
                if watch in done and (exc := watch.exception()) is not None:
                    raise exc
                msg = f"Command timed out after {timeout}s: {cmd[0]}"
                raise TimeoutError(msg)
            with contextlib.suppress(asyncio.CancelledError):
                await watch
            stdout, stderr, _ = work.result()
            # Whatever the tool wrote after the last poll still counts.
            check_disk_budget(self.output_dir, self.max_job_disk)
            returncode = process.returncode
            if returncode is None:
                msg = "Subprocess exited without a return code"
                raise RuntimeError(msg)
            return CompletedProcess(
                args=cmd,
                returncode=returncode,
                stdout=stdout,
                stderr=stderr,
            )

        with tempfile.TemporaryDirectory(prefix="home-", ignore_cleanup_errors=True) as home:
            return asyncio.run(_run(home))

    def generate_archive(self, extracted_dir: Path | None = None) -> str:
        """Zip the extracted files and remove the directory."""
        if extracted_dir is None:
            extracted_dir = self.get_extracted_dir()
        # -snl stores a symlink as a link: never archive the file it points to.
        zip_data = self.run_command(
            ["7z", "a", "-snl", f"../{self.name}.7z", "*"],
            cwd=extracted_dir,
        )
        remove_tree(extracted_dir)
        return zip_data.stderr

    def update_result(self, result: dict[str, Any]) -> None:
        """Thread-safe and process-safe JSON update using lock file and atomic replace."""
        json_file = self.output_dir / "results.json"
        new_data = {self.name: result}
        lock_file = json_file.with_suffix(json_file.suffix + ".lock")
        tmp_file = json_file.with_suffix(json_file.suffix + ".tmp")

        json_file.parent.mkdir(parents=True, exist_ok=True)

        with _thread_lock, lock_file.open("w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # synchronizes across processes

            try:
                # Read existing JSON
                data: dict[Any, Any] = {}
                if json_file.exists():
                    try:
                        with json_file.open(encoding="utf-8") as f:
                            data = json.load(f)
                    except json.JSONDecodeError:
                        data = {}

                # Update with new data
                data.update(new_data)

                # Write safely to a temp file
                with tmp_file.open("w", encoding="utf-8") as f:
                    json.dump(data, f, sort_keys=False)

                tmp_file.replace(json_file)  # ensures file write is atomic
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def get_extracted_dir(self) -> Path:
        """Get the extracted directory path. Can be overridden but work as it is."""
        return self.output_dir / self.name

    @overload
    def build_cmd(self) -> list[str]: ...

    @overload
    def build_cmd(self, password: str) -> list[str]: ...

    def build_cmd(self, password: str | None = None) -> list[str]:
        """Build the command to run. Can be overridden."""
        _ = password
        if self.cmd is None:
            msg = "cmd must be set or build_cmd overridden"
            raise NotImplementedError(msg)
        return self.cmd

    def get_results(self, password: str | None = None) -> dict[str, Any]:
        """Get results of command before returning."""
        result: dict[str, Any]
        extracted_dir = None
        if self.has_archive:
            extracted_dir = self.get_extracted_dir()
            if self.make_folder:
                extracted_dir.mkdir(parents=True, exist_ok=True)

        cmd: list[str]
        if password:
            cmd = list(map(str, self.build_cmd(password)))
        else:
            cmd = list(map(str, self.build_cmd()))
        data = self.run_command(cmd, cwd=self.output_dir)
        returncode = data.returncode
        stderr = data.stderr
        stdout = data.stdout

        zip_exists = False
        if extracted_dir and extracted_dir.exists() and any(extracted_dir.iterdir()):
            self.generate_archive(extracted_dir)  # keep archive
            zip_exists = True

        if self.is_error(returncode, stdout, stderr, zip_exist=zip_exists):
            result = {
                "status": "error",
            }
            result["error"] = self.process_error(stdout, stderr)
        else:
            result = {
                "status": "ok",
                "output": self.process_output(stdout, stderr),
            }
            note: str | None = self.process_note(stdout, stderr)
            if note:
                result["note"] = note
            if zip_exists:
                result["download"] = f"/download/{self.output_dir.name}/{self.name}"
        return result

    @overload
    def analyze(self) -> None: ...

    @overload
    def analyze(self, password: str) -> None: ...

    def analyze(self, password: str | None = None) -> None:
        """Run the subprocess command and handle results."""
        result: dict[str, Any]
        try:
            result = self.get_results(password)
            for _ in range(1, self.max_attempts):
                if result["status"] != "error":
                    break
                result = self.get_results(password)
            self.update_result(result)
        except DiskBudgetExceededError as e:
            # Attacker-controlled and expected: record it, drop what this tool
            # extracted, and keep it out of Sentry (no re-raise).
            self.discard_extraction()
            (self.output_dir / f"{self.name}.7z").unlink(missing_ok=True)
            self.update_result({"status": "error", "error": str(e)})
        except (RuntimeError, ValueError, OSError, TimeoutError) as e:
            if self.has_archive:
                # Never leave a half-processed extraction in the results volume.
                self.discard_extraction()
            self.update_result({"status": "error", "error": str(e)})
            raise

    def discard_extraction(self) -> None:
        """Remove what this tool extracted, best effort."""
        with contextlib.suppress(OSError):
            remove_tree(self.get_extracted_dir())

    def is_error(self, returncode: int, stdout: str, stderr: str, *, zip_exist: bool) -> bool:
        """Check if the result is an error."""
        _ = returncode, stdout, zip_exist
        return len(stderr) > 0

    def process_output(self, stdout: str, stderr: str) -> str | list[str] | dict[str, str]:
        """Process the stdout into a list of lines."""
        _ = stderr
        return [line for line in stdout.split("\n") if line] if stdout else []

    def process_error(self, stdout: str, stderr: str) -> str:
        """Process the stderr."""
        _ = stdout
        return stderr

    def process_note(self, stdout: str, stderr: str) -> str | None:
        """Process the stdout for informational purposes."""
        _ = stdout, stderr
        return None
