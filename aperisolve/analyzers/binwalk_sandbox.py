"""Run binwalk so that nothing it extracts can be a symlink.

Usage (Debian's python, where the ``binwalk`` package lives)::

    /usr/bin/python3 -I binwalk_sandbox.py <binwalk args> <file>

binwalk hands each carve to an external extractor (``tar``, ``7z``,
``unsquashfs``...) inside one extraction tree, then sanitizes the symlinks
those extractors created. Its sanitizer misses some of them (a member named
like the carve itself, a link added to an already-listed directory), and the
next carve is then written *through* the link, anywhere the worker can write.
Here every symlink under the extraction tree is deleted after each extractor
run, before binwalk writes anything else. binwalk also gets an empty private
HOME, so it never loads plugins or rules from the shared ``/tmp``.

Standalone on purpose: it runs under the system python, not the app's venv,
and must not import ``aperisolve``.
"""

import os
import stat
import sys
import tempfile
from pathlib import Path


def _raise(err: OSError) -> None:
    raise err


def purge_symlinks(root: Path) -> None:
    """Delete every symlink under ``root`` (never following one).

    Fails closed: an extracted directory can arrive unreadable (a tar member
    with mode 0311 hides its links from a plain walk, which skips it
    silently), so each directory is made 0700 before it is listed, and any
    error left after that propagates and kills the binwalk run. Every call is
    relative to a directory fd, so a tree nested past PATH_MAX is purged too.
    """
    if root.is_symlink():
        root.unlink()
        return
    if not root.exists():
        return
    root.chmod(0o700)
    for _, dirs, files, top in os.fwalk(root, onerror=_raise):
        subdirs = []
        for name in (*dirs, *files):
            mode = os.stat(name, dir_fd=top, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                os.unlink(name, dir_fd=top)
            elif stat.S_ISDIR(mode):
                os.chmod(name, 0o700, dir_fd=top)
                subdirs.append(name)
        dirs[:] = subdirs


def main() -> None:
    """Patch binwalk's extractor, then run the binwalk CLI on ``sys.argv``."""
    # Same directory binwalk extracts to (BinwalkAnalyzer.get_extracted_dir).
    root = Path.cwd() / f"_{Path(sys.argv[-1]).name}.extracted"
    with tempfile.TemporaryDirectory(prefix="binwalk-home-") as home:
        os.environ["HOME"] = home
        from binwalk.__main__ import main as binwalk_main  # noqa: PLC0415  # ty: ignore[import-not-found]
        from binwalk.modules.extractor import Extractor  # noqa: PLC0415  # ty: ignore[import-not-found]

        execute = Extractor.execute
        build = Extractor.build_output_directory

        def safe_execute(self: Extractor, *args: object, **kwargs: object) -> object:
            try:
                return execute(self, *args, **kwargs)
            finally:
                purge_symlinks(root)

        def safe_build(self: Extractor, path: str) -> str:
            # If _<file>.extracted already exists (a leftover, a concurrent
            # run), binwalk extracts to _<file>-0.extracted, which the purge
            # never sees. Refuse any extraction outside ``root``.
            directory = build(self, path)
            if os.path.commonpath([str(root), directory]) != str(root):
                msg = f"binwalk extraction outside {root}: {directory}"
                raise RuntimeError(msg)
            return directory

        Extractor.execute = safe_execute
        Extractor.build_output_directory = safe_build
        sys.argv[0] = "binwalk"
        binwalk_main()
        purge_symlinks(root)


if __name__ == "__main__":
    main()
