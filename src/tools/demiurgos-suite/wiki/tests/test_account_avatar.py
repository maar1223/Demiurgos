"""Account avatar (account-avatar).

Unit coverage for ``account_avatar.normalize_avatar`` (square center crop,
downscale to at most 128x128, WebP re-encode, size caps, rejects) and
integration coverage for GET/PUT/DELETE /api/auth/avatar (auth gates, round
trip, removal, persistence in the account slot).
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _p in (str(_WIKI), str(_SUITE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import account_avatar  # noqa: E402
import api_server  # noqa: E402
from test_api_auth import (  # noqa: E402
    PASSWORD,
    _account_slot,
    _create_account,
    _login,
    _make_vault_client,
)


def _image_data_url(
    width: int,
    height: int,
    *,
    fmt: str = "PNG",
    mime: str = "image/png",
    color: tuple[int, int, int] = (200, 30, 30),
) -> str:
    image = Image.new("RGB", (width, height), color)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    raw = buffer.getvalue()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _decode_data_url(data_url: str) -> tuple[str, bytes]:
    header, encoded = data_url.split(",", 1)
    return header, base64.b64decode(encoded)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


# ---------------------------------------------------------------------------
# Unit — account_avatar.normalize_avatar
# ---------------------------------------------------------------------------


def test_normalize_avatar_outputs_small_square_webp():
    out = account_avatar.normalize_avatar(_image_data_url(400, 200))

    header, raw = _decode_data_url(out)
    assert header == "data:image/webp;base64"
    assert len(out) <= account_avatar.AVATAR_MAX_DATA_URL_CHARS
    with Image.open(io.BytesIO(raw)) as image:
        assert image.format == "WEBP"
        assert image.size == (128, 128)


def test_normalize_avatar_center_crops_and_never_upscales():
    out = account_avatar.normalize_avatar(_image_data_url(200, 100))

    _, raw = _decode_data_url(out)
    with Image.open(io.BytesIO(raw)) as image:
        assert image.size == (100, 100)


def test_normalize_avatar_accepts_jpeg_and_webp_inputs():
    for fmt, mime in (("JPEG", "image/jpeg"), ("WEBP", "image/webp")):
        out = account_avatar.normalize_avatar(
            _image_data_url(300, 300, fmt=fmt, mime=mime)
        )
        header, raw = _decode_data_url(out)
        assert header == "data:image/webp;base64"
        with Image.open(io.BytesIO(raw)) as image:
            assert image.size == (128, 128)


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not-a-data-url",
        "data:image/png,missing-base64-marker",
        "data:text/plain;base64,aGVsbG8=",
        "data:image/svg+xml;base64," + _b64(b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        "data:image/png;base64,!!!not-base64!!!",
        "data:image/png;base64," + _b64(b"definitely not an image"),
    ],
)
def test_normalize_avatar_rejects_invalid_payloads(payload):
    with pytest.raises(account_avatar.AvatarError):
        account_avatar.normalize_avatar(payload)


def test_normalize_avatar_rejects_oversized_payload():
    oversized = _b64(b"0" * (account_avatar.AVATAR_MAX_INPUT_BYTES + 1))
    with pytest.raises(account_avatar.AvatarError):
        account_avatar.normalize_avatar("data:image/png;base64," + oversized)


# ---------------------------------------------------------------------------
# Integration — /api/auth/avatar
# ---------------------------------------------------------------------------


@pytest.fixture()
def avatar_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    client = _make_vault_client(tmp_path, monkeypatch, vault_enabled=True)
    _create_account(client)
    _login(client, password=PASSWORD)
    yield client
    api_server._LOCAL_STATE = None
    api_server._password_rate_limiter.reset()
    api_server._words_rate_limiter.reset()
    with api_server._local_session_lock:
        api_server._recovery_tokens.clear()


@pytest.fixture()
def vault_off_avatar_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    client = _make_vault_client(tmp_path, monkeypatch, vault_enabled=False)
    yield client
    api_server._LOCAL_STATE = None
    api_server._password_rate_limiter.reset()
    api_server._words_rate_limiter.reset()
    with api_server._local_session_lock:
        api_server._recovery_tokens.clear()


def test_avatar_endpoints_forbidden_when_vault_off(vault_off_avatar_client: TestClient):
    client = vault_off_avatar_client
    assert client.get("/api/auth/avatar").status_code == 403
    assert client.put("/api/auth/avatar", json={"image": _image_data_url(64, 64)}).status_code == 403
    assert client.delete("/api/auth/avatar").status_code == 403


def test_avatar_endpoints_require_an_active_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    client = _make_vault_client(tmp_path, monkeypatch, vault_enabled=True)
    _create_account(client)
    try:
        assert client.get("/api/auth/avatar").status_code == 401
        assert (
            client.put("/api/auth/avatar", json={"image": _image_data_url(64, 64)}).status_code
            == 401
        )
        assert client.delete("/api/auth/avatar").status_code == 401
    finally:
        api_server._LOCAL_STATE = None
        api_server._password_rate_limiter.reset()
        api_server._words_rate_limiter.reset()
        with api_server._local_session_lock:
            api_server._recovery_tokens.clear()


def test_avatar_round_trip_persists_in_the_account_slot(avatar_client: TestClient):
    assert avatar_client.get("/api/auth/avatar").json() == {"avatar": None}

    uploaded = avatar_client.put(
        "/api/auth/avatar", json={"image": _image_data_url(300, 300)}
    )
    assert uploaded.status_code == 200, uploaded.text
    avatar = uploaded.json()["avatar"]
    header, raw = _decode_data_url(avatar)
    assert header == "data:image/webp;base64"
    with Image.open(io.BytesIO(raw)) as image:
        assert image.size == (128, 128)
    assert len(avatar) <= account_avatar.AVATAR_MAX_DATA_URL_CHARS

    assert avatar_client.get("/api/auth/avatar").json() == {"avatar": avatar}
    assert _account_slot(avatar_client).get("avatar") == avatar


def test_avatar_rejects_invalid_image_and_keeps_previous(
    avatar_client: TestClient,
):
    first = avatar_client.put(
        "/api/auth/avatar", json={"image": _image_data_url(80, 80)}
    ).json()["avatar"]

    rejected = avatar_client.put(
        "/api/auth/avatar", json={"image": "data:image/png;base64,AAAA"}
    )
    assert rejected.status_code == 422
    assert avatar_client.get("/api/auth/avatar").json() == {"avatar": first}
    assert _account_slot(avatar_client).get("avatar") == first


def test_avatar_can_be_removed_and_removal_is_idempotent(avatar_client: TestClient):
    avatar_client.put("/api/auth/avatar", json={"image": _image_data_url(64, 64)})

    removed = avatar_client.delete("/api/auth/avatar")
    assert removed.status_code == 200
    assert removed.json() == {"avatar": None}
    assert avatar_client.get("/api/auth/avatar").json() == {"avatar": None}
    assert _account_slot(avatar_client).get("avatar") is None

    again = avatar_client.delete("/api/auth/avatar")
    assert again.status_code == 200
    assert again.json() == {"avatar": None}
