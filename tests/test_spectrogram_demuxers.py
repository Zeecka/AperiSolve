"""ffmpeg only demuxes audio: a playlist upload must not read other files.

GHSA-j8p3: an ``#EXTM3U`` upload is tagged audio, and ffmpeg's HLS demuxer
opened the local files it names (any worker-readable path ending in an allowed
extension, or a symlink left by another job) and drew them into waveform.png.
"""

import json
import shutil
import subprocess
import wave
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from aperisolve.analyzers.base_analyzer import SubprocessAnalyzer
from aperisolve.analyzers.spectrogram import SpectrogramAnalyzer

NO_FFMPEG = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def _wav(path: Path) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(bytes(range(256)) * 32)


def _status(out: Path) -> str:
    return json.loads((out / "results.json").read_text())["spectrogram"]["status"]


def test_ffmpeg_is_limited_to_audio_demuxers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The demuxer allowlist is passed before -i and holds no playlist demuxer."""
    seen: list[list[str]] = []

    def fake_run(
        _self: SubprocessAnalyzer,
        cmd: list[str],
        cwd: Path | None = None,
    ) -> CompletedProcess[str]:
        _ = cwd
        seen.append(cmd)
        return CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(SubprocessAnalyzer, "run_command", fake_run)
    upload = tmp_path / "x.m3u8"
    upload.write_text("#EXTM3U\n")
    # ffmpeg runs inside the analyzer's subprocess; call its decode step directly.
    SpectrogramAnalyzer(upload, tmp_path)._decode()  # noqa: SLF001

    cmd = seen[0]
    assert cmd.index("-format_whitelist") < cmd.index("-i")
    allowed = set(cmd[cmd.index("-format_whitelist") + 1].split(","))
    assert not allowed & {"hls", "concat", "dash", "image2", "ffmetadata", "tee"}


@NO_FFMPEG
def test_playlist_upload_cannot_read_a_local_file(tmp_path: Path) -> None:
    """A playlist naming a local audio file is refused, not decoded."""
    src = tmp_path / "src.wav"
    _wav(src)
    secret = tmp_path / "secret.ts"  # a segment type HLS accepts
    subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-i", str(src), "-c:a", "mp2", "-f", "mpegts", str(secret)],  # noqa: S607
        check=True,
    )
    upload = tmp_path / "leak.m3u8"
    upload.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{secret}\n#EXT-X-ENDLIST\n")
    out = tmp_path / "out"
    out.mkdir()

    SpectrogramAnalyzer.execute(upload, out)

    assert _status(out) == "error"
    assert not (out / "waveform.png").exists()


@NO_FFMPEG
def test_real_audio_still_goes_through_ffmpeg(tmp_path: Path) -> None:
    """A FLAC upload (not stdlib-decodable) still renders."""
    src = tmp_path / "src.wav"
    _wav(src)
    flac = tmp_path / "tone.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), str(flac)], check=True)  # noqa: S603, S607
    out = tmp_path / "out"
    out.mkdir()

    SpectrogramAnalyzer.execute(flac, out)

    assert _status(out) == "ok"
    assert (out / "waveform.png").exists()
