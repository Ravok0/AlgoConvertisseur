import base64

import pytest
from fastapi import HTTPException

from v2_backend.attachments import prepare_attachments


def test_plain_text_fiche_is_extracted():
    raw = "Algorithme Somme\nDébut\nFin".encode("utf-8")
    images, documents = prepare_attachments([{
        "name": "fiche.algo",
        "mime_type": "text/plain",
        "data": base64.b64encode(raw).decode("ascii"),
    }])
    assert images == []
    assert documents == [{"name": "fiche.algo", "text": "Algorithme Somme\nDébut\nFin"}]


def test_photo_is_prepared_for_gemini_vision():
    raw = b"fake-image-bytes"
    images, documents = prepare_attachments([{
        "name": "algorithme.png",
        "mime_type": "image/png",
        "data": base64.b64encode(raw).decode("ascii"),
    }])
    assert documents == []
    assert images[0]["mime_type"] == "image/png"
    assert base64.b64decode(images[0]["data"]) == raw


def test_jfif_photo_is_accepted_with_browser_octet_stream_mime():
    raw = b"fake-jfif-image-bytes"
    images, documents = prepare_attachments([{
        "name": "photo.jfif",
        "mime_type": "application/octet-stream",
        "data": base64.b64encode(raw).decode("ascii"),
    }])
    assert documents == []
    assert images[0]["mime_type"] == "image/jpeg"
    assert base64.b64decode(images[0]["data"]) == raw


def test_rejects_unsupported_file_type():
    with pytest.raises(HTTPException) as error:
        prepare_attachments([{
            "name": "programme.exe",
            "mime_type": "application/octet-stream",
            "data": base64.b64encode(b"nope").decode("ascii"),
        }])
    assert error.value.status_code == 415


def test_rejects_more_than_three_files():
    attachment = {
        "name": "note.txt",
        "mime_type": "text/plain",
        "data": base64.b64encode(b"hello").decode("ascii"),
    }
    with pytest.raises(HTTPException) as error:
        prepare_attachments([attachment] * 4)
    assert error.value.status_code == 413


def test_algo_file_accepts_browser_octet_stream_mime():
    raw = "Algorithme Test\\nDébut\\nFin".encode("utf-8")
    images, documents = prepare_attachments([{
        "name": "fiche.algo",
        "mime_type": "application/octet-stream",
        "data": base64.b64encode(raw).decode("ascii"),
    }])
    assert images == []
    assert documents == [{"name": "fiche.algo", "text": "Algorithme Test\\nDébut\\nFin"}]
