"""binwalk extraction must never write or archive anything outside the job folder.

binwalk's own symlink sanitizer misses three cases: a tar member named like the
carve itself (``0.tar`` -> /tmp), a link added to an already-extracted
directory, and a link inside a directory extracted without its read bit. The
next carve is then written through the link: into the then-shared HOME=/tmp
(binwalk plugins, ``.ExifTool_config``) = code execution in every later job,
or into ``binwalk.7z`` = file disclosure. ``binwalk_sandbox.py``
deletes every symlink after each extractor; ``7z a -snl`` never follows one.
"""

import io
import subprocess
import tarfile
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from aperisolve.analyzers.base_analyzer import SubprocessAnalyzer
from aperisolve.analyzers.binwalk import SANDBOX, SYSTEM_PYTHON, BinwalkAnalyzer
from aperisolve.analyzers.binwalk_sandbox import purge_symlinks


def _tar(members: list[tuple[str, str, bytes | str | int | None]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for name, kind, val in members:
            ti = tarfile.TarInfo(name)
            if kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, str(val)
                t.addfile(ti)
            elif kind == "dir":
                ti.type, ti.mode = tarfile.DIRTYPE, int(val) if isinstance(val, int) else 0o755
                t.addfile(ti)
            else:
                data = val if isinstance(val, bytes) else b""
                ti.size, ti.mode = len(data), 0o644
                t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def gap_a(outside: Path) -> bytes:
    """Tar A: ``0.tar`` -> outside, skipped by the sanitizer; tar B writes through it."""
    return _tar([("0.tar", "sym", str(outside))]) + _tar(
        [("0.tar/.ExifTool_config", "file", b"1;\n")],
    )


def gap_b(outside: Path) -> bytes:
    """Link added inside an already-listed dir is never sanitized; 3rd carve writes through it."""
    return (
        _tar([("d", "dir", None), ("d/keep", "file", b"x\n")])
        + _tar([("d/l", "sym", str(outside))])
        + _tar([("d/pad", "file", b"y\n"), ("d/l/.ExifTool_config", "file", b"1;\n")])
    )


def gap_perm(outside: Path) -> bytes:
    """Link hidden in a 0311 dir (no read bit): a plain walk skips it, tar B writes through."""
    return _tar([("d", "dir", 0o311), ("d/l", "sym", str(outside))]) + _tar(
        [("d/l/.ExifTool_config", "file", b"1;\n")],
    )


def test_purge_symlinks_removes_every_link(tmp_path: Path) -> None:
    """Links (to dirs, to files, dangling, nested) go; regular content stays."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("s")
    root = tmp_path / "root"
    (root / "d" / "e").mkdir(parents=True)
    (root / "d" / "keep").write_text("k")
    (root / "to_dir").symlink_to(outside)
    (root / "d" / "e" / "to_file").symlink_to(outside / "secret")
    (root / "d" / "dangling").symlink_to(tmp_path / "missing")

    purge_symlinks(root)

    left = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
    assert left == ["d", "d/e", "d/keep"]
    assert (outside / "secret").read_text() == "s"


def test_purge_symlinks_reaches_unreadable_dirs(tmp_path: Path) -> None:
    """A link inside a 0311 / 0100 dir is still found and deleted (fail closed)."""
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    for mode in (0o311, 0o100):
        hidden = root / f"d{mode:o}"
        hidden.mkdir(parents=True)
        (hidden / "l").symlink_to(outside)
        hidden.chmod(mode)

    purge_symlinks(root)

    for hidden in root.iterdir():  # readable again, or rglob would skip them too
        hidden.chmod(0o700)
    assert not [p for p in root.rglob("*") if p.is_symlink()]
    assert sorted(p.name for p in root.iterdir()) == ["d100", "d311"]


def test_binwalk_runs_through_sandbox(tmp_path: Path) -> None:
    """Binwalk is started by the sandbox, isolated (-I: no cwd/binwalk.py on sys.path)."""
    cmd = BinwalkAnalyzer(tmp_path / "img.png", tmp_path / "out").build_cmd()
    assert cmd[:3] == [SYSTEM_PYTHON, "-I", str(SANDBOX)]
    assert SANDBOX.is_file()


def test_archive_stores_links_as_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``7z a`` gets -snl, so a surviving link is never followed into the download."""
    seen: list[list[str]] = []

    def fake_run(
        _self: SubprocessAnalyzer,
        cmd: list[str],
        cwd: Path | None = None,
    ) -> CompletedProcess[str]:
        _ = cwd
        seen.append(cmd)
        return CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(SubprocessAnalyzer, "run_command", fake_run)
    extracted = tmp_path / "out" / "binwalk"
    extracted.mkdir(parents=True)
    BinwalkAnalyzer(tmp_path / "img.png", tmp_path / "out").generate_archive(extracted)
    assert seen[0][:3] == ["7z", "a", "-snl"]


def _system_binwalk() -> bool:
    try:
        return subprocess.run([SYSTEM_PYTHON, "-c", "import binwalk"], check=False).returncode == 0  # noqa: S603
    except OSError:
        return False


@pytest.mark.skipif(
    not _system_binwalk(),
    reason="Debian binwalk not installed (runs in the image)",
)
@pytest.mark.parametrize("make", [gap_a, gap_b, gap_perm])
def test_binwalk_writes_nothing_outside(tmp_path: Path, make: object) -> None:
    """Both sanitizer gaps: nothing lands outside, no link is left to archive."""
    outside = tmp_path / "outside"
    outside.mkdir()
    out = tmp_path / "job" / "out"
    out.mkdir(parents=True)
    upload = out.parent / "upload.tar"
    upload.write_bytes(make(outside))  # type: ignore[operator]

    analyzer = BinwalkAnalyzer(upload, out)
    subprocess.run(  # noqa: S603
        analyzer.build_cmd(),
        cwd=out,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home")},
        capture_output=True,
        check=False,
        timeout=120,
    )

    assert list(outside.iterdir()) == []
    extracted = analyzer.get_extracted_dir()
    assert extracted.is_dir()
    assert not [p for p in extracted.rglob("*") if p.is_symlink()]


@pytest.mark.skipif(
    not _system_binwalk(),
    reason="Debian binwalk not installed (runs in the image)",
)
def test_binwalk_never_extracts_beside_an_existing_root(tmp_path: Path) -> None:
    """With ``_<file>.extracted`` already there, binwalk would use ``-0``, unpurged.

    Two jobs on one submission (an upload race) or a leftover root put binwalk
    in a root the sandbox never purged: the Gap-B link survived and the next
    carve wrote through it. The sandbox now refuses any root but its own.
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    out = tmp_path / "job" / "out"
    out.mkdir(parents=True)
    upload = out.parent / "upload.tar"
    upload.write_bytes(gap_b(outside))
    analyzer = BinwalkAnalyzer(upload, out)
    analyzer.get_extracted_dir().mkdir()

    subprocess.run(  # noqa: S603
        analyzer.build_cmd(),
        cwd=out,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home")},
        capture_output=True,
        check=False,
        timeout=120,
    )

    assert list(outside.iterdir()) == []
    assert not [p for p in out.rglob("*") if p.is_symlink()]
