"""Tests for the upload happy path, deduplication and validation errors."""

import io
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from PIL import Image as PILImage
from sqlalchemy import insert
from werkzeug.test import TestResponse

from aperisolve import app as app_module
from aperisolve.config import JOB_TIMEOUT
from aperisolve.models import Image, Submission, UploadLog, db

EnqueueCall = tuple[tuple[object, ...], dict[str, object]]


def _png_bytes() -> bytes:
    """Return a tiny valid 2x2 PNG."""
    buffer = io.BytesIO()
    PILImage.new("RGB", (2, 2), color=(128, 64, 32)).save(buffer, format="PNG")
    return buffer.getvalue()


def _post_image(client: FlaskClient, data: bytes, filename: str) -> TestResponse:
    """Upload raw bytes as an image file field."""
    return client.post(
        "/upload",
        data={"image": (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
    )


@pytest.fixture
def enqueue_calls(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> list[EnqueueCall]:
    """Capture RQ enqueue calls and point RESULT_FOLDER at a temp dir."""
    monkeypatch.setattr(app_module, "RESULT_FOLDER", tmp_path)
    calls: list[EnqueueCall] = []

    def _record(*args: object, **kwargs: object) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(app.config["REDIS_QUEUE"], "enqueue", _record)
    return calls


def test_upload_creates_rows_and_enqueues(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """A first upload persists rows, writes a log and enqueues one job."""
    response = _post_image(client, _png_bytes(), "tiny.png")
    assert response.status_code == 200
    sub_hash = response.get_json()["submission_hash"]

    with app.app_context():
        submission = db.session.get(Submission, sub_hash)
        assert submission is not None
        assert submission.status == "pending"
        image = db.session.get(Image, submission.image_hash)
        assert image is not None
        assert Path(image.file).exists()
        assert UploadLog.query.count() == 1

    assert len(enqueue_calls) == 1
    args, kwargs = enqueue_calls[0]
    assert args == ("aperisolve.workers.analyze_image", sub_hash)
    assert kwargs.get("job_timeout") == JOB_TIMEOUT


def test_upload_enqueues_cleanup_off_request_path(
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the interval lock is free, cleanup is enqueued, never run inline.

    Running the retention sweep synchronously in the request risked a gunicorn
    worker-timeout abort (issue #191), so the request path must only enqueue.
    """
    monkeypatch.setattr(app_module, "_acquire_cleanup_lock", lambda _app: True)
    ran_inline = False

    def _fail_if_inline() -> None:
        nonlocal ran_inline
        ran_inline = True

    monkeypatch.setattr(app_module, "cleanup_old_entries", _fail_if_inline)

    response = _post_image(client, _png_bytes(), "tiny.png")
    assert response.status_code == 200
    assert not ran_inline, "cleanup must not run inline in the request"

    cleanup_calls = [c for c in enqueue_calls if c[0] == ("aperisolve.tasks.cleanup_sweep_job",)]
    assert len(cleanup_calls) == 1
    assert cleanup_calls[0][1].get("job_timeout") == JOB_TIMEOUT


def test_upload_skips_cleanup_enqueue_when_lock_held(
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A held interval lock (cron owns it) means no cleanup job is queued."""
    monkeypatch.setattr(app_module, "_acquire_cleanup_lock", lambda _app: False)

    response = _post_image(client, _png_bytes(), "tiny.png")
    assert response.status_code == 200
    assert all(c[0] != ("aperisolve.tasks.cleanup_sweep_job",) for c in enqueue_calls)


def test_duplicate_upload_returns_same_hash_without_second_enqueue(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """An identical re-upload is deduplicated but still logged."""
    png = _png_bytes()
    first = _post_image(client, png, "tiny.png")
    second = _post_image(client, png, "tiny.png")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.get_json()["submission_hash"] == first.get_json()["submission_hash"]
    assert len(enqueue_calls) == 1
    with app.app_context():
        assert UploadLog.query.count() == 2


def test_upload_losing_the_insert_race_does_not_enqueue(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two identical uploads in flight: only the one whose insert wins enqueues.

    A second job on the same submission runs every analyzer again in the same
    folder at the same time; binwalk then extracted to a root its sandbox never
    purged, and a planted symlink there gave code execution.
    """
    png = _png_bytes()
    sub_hash = _post_image(client, png, "tiny.png").get_json()["submission_hash"]
    with app.app_context():
        row = db.session.get(Submission, sub_hash)
        assert row is not None
        values = {c.name: getattr(row, c.name) for c in Submission.__table__.columns}
        db.session.delete(row)
        db.session.commit()

    real = app_module._get_or_create_image  # noqa: SLF001

    def _concurrent_insert(*args: object) -> Image:
        """Insert the row as the other request would, after this one's lookup missed."""
        image = real(*args)  # type: ignore[arg-type]
        db.session.execute(insert(Submission).values(**values))
        db.session.commit()
        return image

    monkeypatch.setattr(app_module, "_get_or_create_image", _concurrent_insert)
    second = _post_image(client, png, "tiny.png")

    assert second.status_code == 200
    assert second.get_json()["submission_hash"] == sub_hash
    assert [c for c in enqueue_calls if c[0][0] == "aperisolve.workers.analyze_image"] == [
        enqueue_calls[0],
    ]


def test_password_cannot_alias_deep_analysis(
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """Password "deep_analysis" must not share a submission with deep analysis on.

    The old key was md5(image + password + b"deep_analysis"): the first upload
    claimed the second one's row, and the second got its results without the
    deep analyzers ever running.
    """
    png = _png_bytes()
    first = client.post(
        "/upload",
        data={"image": (io.BytesIO(png), "a.png"), "password": "deep_analysis"},
        content_type="multipart/form-data",
    )
    second = client.post(
        "/upload",
        data={"image": (io.BytesIO(png), "b.png"), "deep": "true"},
        content_type="multipart/form-data",
    )
    assert first.get_json()["submission_hash"] != second.get_json()["submission_hash"]
    assert len(enqueue_calls) == 2


def test_renamed_upload_is_deduplicated(
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """Same bytes under another name hit the cache: no second analysis."""
    png = _png_bytes()
    first = _post_image(client, png, "tiny.png")
    second = _post_image(client, png, "renamed.png")

    assert second.get_json()["submission_hash"] == first.get_json()["submission_hash"]
    assert len(enqueue_calls) == 1


def test_upload_without_extension_stores_as_bin(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """A filename with no extension is accepted; detection is content-based."""
    response = _post_image(client, b"not an image", "noextension")
    assert response.status_code == 200
    sub_hash = response.get_json()["submission_hash"]

    with app.app_context():
        submission = db.session.get(Submission, sub_hash)
        assert submission is not None
        image = db.session.get(Image, submission.image_hash)
        assert image is not None
        assert Path(image.file).name == f"{image.hash}.bin"
    assert len(enqueue_calls) == 1


def test_upload_with_empty_filename_is_rejected(
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],
) -> None:
    """An empty filename means no usable image was provided."""
    response = _post_image(client, b"not an image", "")
    assert response.status_code == 400
    assert "error" in response.get_json()
    assert not enqueue_calls


def test_upload_with_hostile_extension_stores_as_bin(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],  # noqa: ARG001 -- redirects RESULT_FOLDER to tmp_path
) -> None:
    """GHSA-m5f8-qc9j-mc55: a Tcl/shell-metacharacter extension never reaches disk.

    Detection is content-based, so collapsing the stored extension to "bin"
    does not affect analyzer gating; it only keeps the hostile characters out
    of every analyzer's argv/path.
    """
    hostile_name = "abc.jpg}; exec sh -c {id>p}; #"
    response = _post_image(client, _png_bytes(), hostile_name)
    assert response.status_code == 200
    sub_hash = response.get_json()["submission_hash"]

    with app.app_context():
        submission = db.session.get(Submission, sub_hash)
        assert submission is not None
        assert submission.filename == hostile_name
        image = db.session.get(Image, submission.image_hash)
        assert image is not None
        assert Path(image.file).name == f"{image.hash}.bin"


def test_upload_with_200_char_filename_returns_200_not_500(
    app: Flask,
    client: FlaskClient,
    enqueue_calls: list[EnqueueCall],  # noqa: ARG001 -- redirects RESULT_FOLDER to tmp_path
) -> None:
    """A filename past the 128-char DB column is truncated, not a 500.

    SQLite (used in tests) does not enforce VARCHAR length, unlike production
    Postgres, so the regression this guards against (a DataError at commit)
    only reproduces against Postgres; assert the truncation directly instead.
    """
    long_name = ("a" * 196) + ".png"  # 200 chars total
    assert len(long_name) == 200
    response = _post_image(client, _png_bytes(), long_name)
    assert response.status_code == 200
    sub_hash = response.get_json()["submission_hash"]

    with app.app_context():
        submission = db.session.get(Submission, sub_hash)
        assert submission is not None
        assert len(str(submission.filename)) <= 128
