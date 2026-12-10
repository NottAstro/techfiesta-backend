# ruff: noqa: S101  (test assertions)
"""Logo and photo uploads: validation, metadata stripping, storage and serving (FR-CNT-20, FR-CNT-23,
FR-SEC-1, AT-SEC-07; plan §5, CS-2 to CS-5, review H-1).

The first half tests the pure walk (`apps.content.images.inspect`) on the code-built fixtures of
`test_content_images_fixtures.py`; the second half goes through the real routes. The server never decodes an
image, so every fixture is structurally valid rather than decodable."""

from __future__ import annotations

import hashlib
import os
import re
import struct

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, RequestFactory
from django.test.client import encode_multipart
from django.test.utils import CaptureQueriesContext
from rest_framework.parsers import JSONParser, MultiPartParser

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.content import images
from apps.content.models import ContentImage, Sponsor
from apps.content.views import SpeakerListView, SpeakerPhotoView, SponsorLogoView
from tests.content import test_content_images_fixtures as fx
from tests.content.content_helpers import (
    SPEAKERS,
    SPONSORS,
    admin_client,
    audit_rows,
    client_for,
    make_account,
    new_speaker,
    new_sponsor,
    patch,
    refused,
    send,
    upload,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NAME = re.compile(r"[0-9a-f]{32}\.(png|jpg)")


# --- the walk: accepted files ------------------------------------------------------------------------------

ACCEPTED = [
    ("baseline JPEG", fx.jpeg_baseline, "jpg"),
    ("progressive JPEG", fx.jpeg_progressive_two_scans, "jpg"),
    ("CMYK JPEG", fx.jpeg_cmyk, "jpg"),
    ("JPEG with an ICC profile", fx.jpeg_with_icc_app2, "jpg"),
    ("plain PNG", fx.png_plain, "png"),
    ("palette PNG", fx.png_palette, "png"),
    ("interlaced PNG", fx.png_interlaced, "png"),
    ("PNG with contiguous IDAT chunks", fx.png_with_contiguous_idat, "png"),
]


@pytest.mark.srs("FR-CNT-20", "FR-CNT-23", scope="infrastructure")
@pytest.mark.parametrize(("label", "build", "ext"), ACCEPTED, ids=[a[0] for a in ACCEPTED])
def test_a_valid_png_or_jpeg_is_accepted_with_its_dimensions_and_is_stable_when_walked_again(
    label, build, ext
):
    """Mutation caught: refuse a valid structure (progressive, CMYK, palette, interlaced), or a walk whose
    output is not itself a valid input."""
    checked = images.inspect(build())
    assert (checked.ext, checked.width, checked.height) == (
        ext,
        8 if ext == "jpg" else 2,
        8 if ext == "jpg" else 2,
    )
    assert checked.content_type == {"png": "image/png", "jpg": "image/jpeg"}[ext]
    assert images.inspect(checked.data).data == checked.data


# --- the walk: refused files -------------------------------------------------------------------------------


@pytest.mark.srs("FR-CNT-20", "FR-SEC-1", scope="infrastructure")
@pytest.mark.parametrize("label", sorted(fx.NOT_IMAGES))
def test_a_file_of_another_type_is_refused_by_its_signature(label):
    """MZ, ELF, SVG, HTML, GIF, WebP, PDF and text: refused whatever name or content type the client claims.

    Mutation caught: accept `pdf` (the private store's signature table admits it) or trust the extension."""
    with pytest.raises(images.ImageRefused) as refused_:
        images.inspect(fx.NOT_IMAGES[label])
    assert refused_.value.message == images.TYPE_MESSAGE


DAMAGED = [
    ("a bad CRC", fx.png_with_bad_crc),
    ("an unknown critical PNG chunk", fx.png_with_unknown_critical_chunk),
    ("split IDAT chunks", fx.png_with_split_idat),
    ("a lossless JPEG (SOF3)", fx.jpeg_with_sof3),
    ("an arithmetic-coded JPEG", fx.jpeg_with_arithmetic_sof),
    ("two SOF markers", fx.jpeg_with_two_sofs),
    ("a JPEG with no EOI", fx.jpeg_without_eoi),
    ("a scan before the SOF", fx.jpeg_with_sos_before_sof),
    ("a scan with no data", fx.jpeg_with_empty_scan),
    ("a segment longer than the file", fx.jpeg_with_oversized_segment),
    ("a truncated PNG", lambda: fx.png_plain()[:-12]),
    ("a PNG with a doubled IHDR", lambda: fx.png_plain().replace(fx.ihdr(), fx.ihdr() * 2, 1)),
]


@pytest.mark.srs("FR-CNT-20", "FR-SEC-1", scope="infrastructure")
@pytest.mark.parametrize(("label", "build"), DAMAGED, ids=[d[0] for d in DAMAGED])
def test_a_damaged_or_unsupported_structure_is_refused(label, build):
    """H-1: one fixture per case. Mutation caught: any one rule removed (the file would be stored)."""
    with pytest.raises(images.ImageRefused) as refused_:
        images.inspect(build())
    assert refused_.value.message == images.DAMAGED_MESSAGE


@pytest.mark.srs("FR-CNT-20", scope="infrastructure")
@pytest.mark.parametrize("build", [fx.png_of_size, fx.jpeg_of_size], ids=["png", "jpeg"])
def test_4096_pixels_each_side_is_accepted_and_4097_is_refused(build):
    """Mutation caught: an off-by-one at the 4,096 limit, on either axis."""
    assert images.inspect(build(4096, 4096)).width == 4096
    for width, height in ((4097, 1), (1, 4097), (4097, 4097)):
        with pytest.raises(images.ImageRefused) as refused_:
            images.inspect(build(width, height))
        assert refused_.value.message == images.DIMENSION_MESSAGE


@pytest.mark.srs("FR-CNT-20", scope="infrastructure")
def test_zero_bytes_and_more_than_one_mebibyte_are_refused_and_exactly_one_mebibyte_is_accepted():
    """CS-3. Mutation caught: a `>=` where `>` belongs, or no empty check."""
    for data in (b"", fx.png_plain() + bytes(1 << 20)):
        with pytest.raises(images.ImageRefused) as refused_:
            images.inspect(data)
        assert refused_.value.message == images.SIZE_MESSAGE
    base = len(fx.png(before_idat=(fx.png_chunk(b"tEXt", b""),)))
    exact = fx.png(before_idat=(fx.png_chunk(b"tEXt", b"x" * (images.MAX_BYTES - base)),))
    assert len(exact) == images.MAX_BYTES
    assert len(images.inspect(exact).data) < images.MAX_BYTES  # the padding is a dropped chunk
    with pytest.raises(images.ImageRefused):
        images.inspect(exact + b"x")


@pytest.mark.srs("FR-CNT-20", scope="infrastructure")
def test_the_content_length_must_be_present_and_at_most_one_and_a_half_mebibytes():
    """Step 1 of §5.1: judged before the parser reads the body."""
    for bad in (None, "", " ", "-1", "abc", "1.5", str(images.MAX_BODY_BYTES + 1), "１"):
        with pytest.raises(images.ImageRefused) as refused_:
            images.check_content_length(bad)
        assert refused_.value.message == images.LENGTH_MESSAGE, bad
    images.check_content_length(str(images.MAX_BODY_BYTES))
    images.check_content_length("0")


# --- the walk: stripping -----------------------------------------------------------------------------------


def _markers(data: bytes) -> list[int]:
    """The JPEG marker codes of a walked file, in order (entropy data skipped as the walk does)."""
    found, pos = [], 2
    while pos < len(data):
        assert data[pos] == 0xFF
        marker = data[pos + 1]
        found.append(marker)
        if marker == 0xD9:
            break
        pos += 2 + struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        if marker == 0xDA:
            pos = images._skip_entropy(data, pos)
    return found


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_a_progressive_jpeg_keeps_both_scans_and_loses_the_comment_and_app1_between_them():
    """The marker walk resumes after the first scan's entropy data. Mutation caught: a walk that stops at the
    first scan (one SOS), or one that copies the comment and the EXIF through."""
    out = images.inspect(fx.jpeg_progressive_with_com_and_app1_between_scans()).data
    assert out.count(b"\xff\xda") == 2 and b"COMMARK" not in out and b"GPSMARK" not in out
    markers = _markers(out)
    assert 0xFE not in markers and 0xE1 not in markers
    assert markers == [0xDB, 0xC2, 0xC4, 0xDA, 0xDA, 0xD9]  # DQT, SOF2, DHT, SOS, SOS, EOI


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_app2_is_kept_only_for_an_icc_profile():
    out = images.inspect(fx.jpeg_with_non_icc_app2()).data
    assert b"APP2MARK" not in out and 0xE2 not in _markers(out)
    icc = images.inspect(fx.jpeg_with_icc_app2()).data
    assert b"ICCMARK" in icc and 0xE2 in _markers(icc)


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_jfxx_and_embedded_thumbnails_go_and_jfif_is_a_minimal_header():
    """Mutation caught: copy the APP0 through (a thumbnail would carry its own metadata)."""
    out = images.inspect(fx.jpeg_with_jfxx_thumbnail()).data
    assert b"THUMBMARK" not in out and out.count(b"JFIF\x00") == 1 and b"JFXX" not in out
    assert out[2:20] == images.JFIF_MINIMAL
    assert b"JFIFTHUMB" not in images.inspect(fx.jpeg_with_jfif_thumbnail()).data
    assert 0xE0 not in _markers(
        images.inspect(fx.jpeg_with_non_icc_app2()).data
    )  # none added to a file with none


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_data_after_the_primary_eoi_is_cut_not_refused():
    """MPF data and a gain map, or appended HTML. Mutation caught: refuse it (a phone photo would be
    rejected), or keep it (a polyglot)."""
    for build, mark in ((fx.jpeg_with_trailing_mpf, b"MPFMARK"), (fx.jpeg_with_trailing_html, b"AFTERMARK")):
        out = images.inspect(build()).data
        assert mark not in out and out.endswith(b"\xff\xd9") and out.count(b"\xff\xd9") == 1


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_xmp_iptc_and_comments_are_removed_from_a_jpeg():
    out = images.inspect(fx.jpeg_with_xmp_and_iptc()).data
    assert b"XMPMARK" not in out and b"IPTCMARK" not in out


@pytest.mark.srs("FR-CNT-23", scope="infrastructure")
@pytest.mark.parametrize("orientation", [2, 3, 4, 5, 6, 7, 8])
def test_a_non_default_exif_orientation_survives_as_a_minimal_exif_with_nothing_else(orientation):
    """Review Low (K-3): a sideways phone photo stays upright. Only tag 0x0112 is written; the GPS is gone.

    Mutation caught: drop the orientation (the photo would turn), or copy the EXIF through (the GPS stays)."""
    out = images.inspect(fx.jpeg_with_orientation(orientation)).data
    assert b"GPSMARK" not in out and _markers(out).count(0xE1) == 1
    at = out.index(b"\xff\xe1")
    assert struct.unpack(">H", out[at + 2 : at + 4])[0] == 34  # the minimal segment, nothing more
    assert images.exif_orientation(out[at + 4 : at + 36]) == orientation
    assert images.inspect(out).data == out


@pytest.mark.srs("FR-CNT-23", scope="infrastructure")
def test_without_an_orientation_no_exif_is_written_and_a_broken_one_reads_as_the_default():
    out = images.inspect(fx.jpeg_with_exif_without_orientation()).data
    assert 0xE1 not in _markers(out) and b"GPSMARK" not in out
    assert images.inspect(fx.jpeg_with_orientation(1)).data.count(b"Exif") == 0
    for junk in (
        b"Exif\x00\x00",
        b"Exif\x00\x00II",
        b"Exif\x00\x00XX\x00*\x00\x00\x00\x08",
        b"Exif\x00\x00MM\x00*\xff\xff\xff\xff",
    ):
        assert images.exif_orientation(junk) == 1


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_png_text_and_exif_chunks_are_removed_and_the_allowlisted_ones_stay():
    """Mutation caught: keep an ancillary chunk that is not on the allowlist (tEXt, eXIf, iTXt, tIME)."""
    out = images.inspect(fx.png_with_text_and_exif()).data
    for mark in (b"TEXTMARK", b"GPSMARK", b"XMPMARK"):
        assert mark not in out
    for gone in (b"tEXt", b"eXIf", b"iTXt", b"tIME"):
        assert gone not in out
    assert b"gAMA" in out and b"sRGB" in out and out.endswith(fx.png_chunk(b"IEND"))


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_h_1_data_after_iend_is_cut_and_a_late_ancillary_chunk_is_dropped():
    out = images.inspect(fx.png_with_html_after_iend()).data
    assert b"AFTERMARK" not in out and out.endswith(fx.png_chunk(b"IEND"))
    assert b"gAMA" not in images.inspect(fx.png_with_late_ancillary()).data


# --- uploads through the route -----------------------------------------------------------------------------


def _tier_sponsor(client, **fields):
    return new_sponsor(client, **fields)


def _logo_url(sponsor: dict) -> str:
    return f"{SPONSORS}/{sponsor['id']}/logo"


@pytest.mark.srs("FR-CNT-20")
@pytest.mark.srs("AT-SEC-07", "FR-SEC-1", scope="infrastructure")
def test_a_logo_is_stored_under_a_generated_name_with_its_metadata_and_no_file_is_written(settings, tmp_path):
    """AT-SEC-07 (re-proved for images): the upload's name and type are discarded. CS-2: no file, no web root.

    Mutation caught: keep the client's filename, or write the bytes to disk."""
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    settings.MEDIA_ROOT = str(tmp_path / "media")
    client = admin_client()
    sponsor = _tier_sponsor(client)
    response = upload(
        client, _logo_url(sponsor), sponsor, fx.png_with_text_and_exif(), filename="../../evil.php.png"
    )
    assert response.status_code == 200, response.content
    body = response.json()["sponsor"]
    logo = body["logo"]
    row = ContentImage.objects.get()
    assert NAME.fullmatch(row.name) and "evil" not in row.name and row.name == logo["name"]
    assert (row.content_type, row.width, row.height) == ("image/png", 2, 2)
    assert row.sha256 == hashlib.sha256(bytes(row.data)).hexdigest() and row.byte_size == len(bytes(row.data))
    assert b"TEXTMARK" not in bytes(row.data) and bytes(row.data).startswith(b"\x89PNG")
    assert logo["url"] == f"/api/admin/content/images/{row.name}" and logo["byte_size"] == row.byte_size
    assert body["version"] == 2 and row.sponsor_id == sponsor["id"]
    assert not any(files for _root, _dirs, files in os.walk(tmp_path))  # nothing was written anywhere
    assert not (tmp_path / "private").exists() and not (tmp_path / "media").exists()
    (entry,) = audit_rows(AuditAction.SPONSOR_CHANGED, sponsor["id"]).filter(metadata__operation="image_set")
    assert entry.metadata["changes"] == [{"field": "logo", "before": None, "after": row.name}]


def test_a_second_upload_replaces_the_image_and_a_removal_leaves_none():
    client = admin_client()
    sponsor = _tier_sponsor(client)
    first = upload(client, _logo_url(sponsor), sponsor).json()["sponsor"]
    second = upload(client, _logo_url(sponsor), first, fx.jpeg_baseline(), filename="b.jpg").json()["sponsor"]
    assert second["logo"]["name"] != first["logo"]["name"] and second["logo"]["content_type"] == "image/jpeg"
    assert ContentImage.objects.count() == 1 and second["version"] == 3
    removed = send(client, "DELETE", _logo_url(sponsor), {"version": 3, "reason": "Withdrawn"})
    assert removed.status_code == 200 and removed.json()["sponsor"]["logo"] is None
    assert not ContentImage.objects.exists()
    again = refused(send(client, "DELETE", _logo_url(sponsor), {"version": 4}))
    assert again["errors"] == {"logo": "There is no logo to remove."}
    rows = audit_rows(AuditAction.SPONSOR_CHANGED, sponsor["id"]).values_list(
        "metadata__operation", flat=True
    )
    assert list(rows) == ["create", "image_set", "image_set", "image_removed"]


@pytest.mark.parametrize("label", ["svg", "html", "gif", "pdf", "pe"])
def test_an_unaccepted_type_is_refused_on_the_logo_field_and_stores_nothing(label):
    client = admin_client()
    sponsor = _tier_sponsor(client)
    body = refused(upload(client, _logo_url(sponsor), sponsor, fx.NOT_IMAGES[label], filename="logo.png"))
    assert body["errors"] == {"logo": images.TYPE_MESSAGE}
    assert not ContentImage.objects.exists() and Sponsor.objects.get(pk=sponsor["id"]).version == 1


def test_the_content_length_is_checked_before_the_body_is_read():
    """Step 1: a missing, empty or oversized `Content-Length` is refused on the field.

    Mutation caught: no early check (a 10 MB body would be read into memory first)."""
    client = admin_client()
    sponsor = _tier_sponsor(client)
    for meta in ({"CONTENT_LENGTH": ""}, {"CONTENT_LENGTH": str(2 * 1024 * 1024)}):
        body = refused(upload(client, _logo_url(sponsor), sponsor, **meta))
        assert body["errors"] == {"logo": images.LENGTH_MESSAGE}, meta
    assert not ContentImage.objects.exists()


def test_a_file_over_one_mebibyte_is_refused_on_the_field():
    client = admin_client()
    sponsor = _tier_sponsor(client)
    body = refused(upload(client, _logo_url(sponsor), sponsor, fx.png_plain() + bytes(1 << 20)))
    assert body["errors"] == {"logo": images.SIZE_MESSAGE}


@pytest.mark.parametrize("bad", ["+1", " 1", "1 ", "-1", "1.0", "", "１", "²", "0x1", "1" * 11, "abc"])
def test_the_multipart_version_accepts_ascii_digits_only(bad):
    """Review Low: no sign, no spaces, no non-ASCII digits. Mutation caught: `int(raw)` instead of a digit
    check (`+1`, ` 1` and a full-width one would all pass)."""
    client = admin_client()
    sponsor = _tier_sponsor(client)
    body = refused(upload(client, _logo_url(sponsor), sponsor, version=bad))
    assert "version" in body["errors"], bad
    assert not ContentImage.objects.exists()


def test_a_stale_version_is_a_409_and_a_missing_file_or_extra_field_is_a_400():
    client = admin_client()
    sponsor = _tier_sponsor(client)
    stale = refused(upload(client, _logo_url(sponsor), sponsor, version=7), 409)
    assert stale["errors"] == {"version": "The current version is 1."}
    missing = refused(
        client.generic(  # a multipart body with no file part
            "PUT",
            _logo_url(sponsor),
            b'--b\r\nContent-Disposition: form-data; name="version"\r\n\r\n1\r\n--b--\r\n',
            content_type="multipart/form-data; boundary=b",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
    )
    assert missing["errors"] == {"logo": "This field is required."}
    extra = refused(upload(client, _logo_url(sponsor), sponsor, extra={"is_active": "true"}))
    assert extra["errors"] == {"is_active": "This field is not accepted."}
    wrong = refused(upload(client, _logo_url(sponsor), sponsor, field="photo"))
    assert "photo" in wrong["errors"]
    assert not ContentImage.objects.exists()


def test_a_json_body_on_the_upload_route_is_refused_and_both_parsers_are_declared():
    """Review Low: both parsers are declared on the upload view (multipart for PUT, JSON for DELETE); the rest
    of the Admin API reads JSON only."""
    client = admin_client()
    sponsor = _tier_sponsor(client)
    body = refused(send(client, "PUT", _logo_url(sponsor), {"version": 1}))
    assert body["errors"] == {"logo": "Send the image as multipart form data."}
    assert SponsorLogoView.parser_classes == SpeakerPhotoView.parser_classes == [MultiPartParser, JSONParser]
    assert not any(MultiPartParser in getattr(view, "parser_classes", []) for view in (SpeakerListView,))


@pytest.mark.srs("FR-CNT-23")
def test_a_speaker_photo_follows_the_same_rules_on_the_photo_field():
    client = admin_client()
    speaker = new_speaker(client)
    path = f"{SPEAKERS}/{speaker['id']}/photo"
    ok = upload(client, path, speaker, field="photo", filename="me.png")
    assert ok.status_code == 200 and ok.json()["speaker"]["photo"]["content_type"] == "image/png"
    assert ContentImage.objects.get().speaker_id == speaker["id"]
    sideways = upload(
        client, path, ok.json()["speaker"], fx.jpeg_with_orientation(6), field="photo", filename="p.jpg"
    )
    assert sideways.status_code == 200 and b"GPSMARK" not in bytes(ContentImage.objects.get().data)
    bad = refused(upload(client, path, sideways.json()["speaker"], fx.NOT_IMAGES["svg"], field="photo"))
    assert bad["errors"] == {"photo": images.TYPE_MESSAGE}


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.ADMIN])
def test_only_an_admin_may_upload(role):
    sponsor = _tier_sponsor(admin_client())
    response = upload(client_for(make_account(role)), _logo_url(sponsor), sponsor)
    assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
    assert not ContentImage.objects.exists()


# --- serving (CS-4) ----------------------------------------------------------------------------------------


def _published_logo(client, content: bytes | None = None, **fields):
    sponsor = _tier_sponsor(client, **fields)
    sponsor = upload(client, _logo_url(sponsor), sponsor, content).json()["sponsor"]
    sponsor = patch(client, f"{SPONSORS}/{sponsor['id']}", sponsor, is_active=True).json()["sponsor"]
    return sponsor, f"/api/content/images/{sponsor['logo']['name']}"


@pytest.mark.srs("FR-CNT-20", "FR-SEC-1", "AT-SEC-07", scope="infrastructure")
def test_the_public_image_is_served_with_exactly_the_hardened_headers():
    """CS-4: stored type, nosniff, a sandboxing CSP, cross-origin embedding, a strong ETag, one hour of public
    caching, shown inline under its generated name.

    Mutation caught: any header dropped or an attachment/inline mix-up."""
    sponsor, path = _published_logo(admin_client(), fx.png_with_text_and_exif())
    row = ContentImage.objects.get()
    response = Client().get(path)
    assert response.status_code == 200 and response.content == bytes(row.data)
    assert response["Content-Type"] == "image/png"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert response["Cross-Origin-Resource-Policy"] == "cross-origin"
    assert response["Content-Disposition"] == f'inline; filename="{row.name}"'
    assert response["ETag"] == f'"{row.sha256[:32]}"'
    assert response["Cache-Control"] == "public, max-age=3600"
    assert "Set-Cookie" not in response and sponsor["logo"]["name"] == row.name
    head = Client().head(path)
    assert head.status_code == 200 and head["ETag"] == response["ETag"] and head.content == b""


def test_a_jpeg_is_served_as_jpeg():
    _sponsor, path = _published_logo(admin_client(), fx.jpeg_baseline())
    assert path.endswith(".jpg") and Client().get(path)["Content-Type"] == "image/jpeg"


@pytest.mark.srs("FR-CNT-22", scope="infrastructure")
def test_an_image_is_public_only_while_its_owner_is_active_and_exists():
    """Mutation caught: serve any stored image (a draft sponsor's logo would leak)."""
    client = admin_client()
    sponsor, path = _published_logo(client)
    assert Client().get(path).status_code == 200
    off = patch(client, f"{SPONSORS}/{sponsor['id']}", sponsor, is_active=False).json()["sponsor"]
    hidden = Client().get(path)
    assert hidden.status_code == 404 and hidden.json()["code"] == "NOT_FOUND"
    on = patch(client, f"{SPONSORS}/{sponsor['id']}", off, is_active=True).json()["sponsor"]
    assert Client().get(path).status_code == 200
    send(client, "DELETE", f"{SPONSORS}/{sponsor['id']}", {"version": on["version"], "reason": "Gone"})
    assert Client().get(path).status_code == 404 and not ContentImage.objects.exists()


def test_a_malformed_or_unknown_name_is_a_404_and_never_reaches_the_view():
    for path in (
        "/api/content/images/" + "0" * 32 + ".png",  # well-formed, nothing stored
        "/api/content/images/" + "0" * 32 + ".gif",
        "/api/content/images/" + "A" * 32 + ".png",
        "/api/content/images/../admin/config",
        "/api/content/images/%2e%2e%2f" + "0" * 32 + ".png",
        "/api/content/images/short.png",
    ):
        response = Client().get(path)
        assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND", path


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_a_matching_validator_is_a_304_that_never_reads_the_bytes():
    """§5.2: the head read takes the hash and type only. Mutation caught: read `data` before comparing."""
    _sponsor, path = _published_logo(admin_client())
    etag = Client().get(path)["ETag"]
    with CaptureQueriesContext(connection) as full:
        assert Client().get(path).status_code == 200
    with CaptureQueriesContext(connection) as conditional:
        response = Client().get(path, HTTP_IF_NONE_MATCH=etag)
    assert response.status_code == 304 and response.content == b""
    assert any('"data"' in q["sql"] for q in full.captured_queries)
    assert not any('"data"' in q["sql"] for q in conditional.captured_queries)
    assert Client().get(path, HTTP_IF_NONE_MATCH='"different"').status_code == 200


def test_the_admin_route_serves_a_draft_privately_and_only_to_an_admin():
    client = admin_client()
    sponsor = _tier_sponsor(client)
    sponsor = upload(client, _logo_url(sponsor), sponsor).json()["sponsor"]  # still a draft
    admin_path, public_path = sponsor["logo"]["url"], f"/api/content/images/{sponsor['logo']['name']}"
    assert Client().get(public_path).status_code == 404  # the draft is not public
    response = client.get(admin_path)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert response["X-Content-Type-Options"] == "nosniff" and response["Content-Type"] == "image/png"
    assert response["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert Client().get(admin_path).status_code == 401
    assert client_for(make_account(Role.VOLUNTEER)).get(admin_path).status_code == 403
    assert client.get("/api/admin/content/images/" + "0" * 32 + ".png").status_code == 404


@pytest.mark.srs("FR-CNT-23", scope="infrastructure")
def test_a_speaker_photo_is_public_only_while_its_speaker_is_active():
    """Review H M4: the public join admits an image of an ACTIVE speaker, as for a sponsor.

    Mutation caught: change `speaker__is_active=True` to `speaker__isnull=False` in the public image read (a
    draft speaker's photo would be served)."""
    client = admin_client()
    speaker = new_speaker(client)
    speaker_url = f"{SPEAKERS}/{speaker['id']}"
    speaker = upload(client, f"{speaker_url}/photo", speaker, field="photo").json()["speaker"]
    path = f"/api/content/images/{speaker['photo']['name']}"
    hidden = Client().get(path)
    assert hidden.status_code == 404 and hidden.json()["code"] == "NOT_FOUND"  # a draft speaker
    on = patch(client, speaker_url, speaker, is_active=True).json()["speaker"]
    served = Client().get(path)
    assert served.status_code == 200 and served["Content-Type"] == "image/png"
    off = patch(client, speaker_url, on, is_active=False).json()["speaker"]
    assert Client().get(path).status_code == 404 and off["is_active"] is False


@pytest.mark.srs("FR-CNT-23", scope="infrastructure")
def test_a_jpeg_with_more_than_64_scans_is_refused_and_64_are_accepted():
    """Review H L1. Mutation caught: no cap on SOS segments (a client could make every walk and every viewer
    do unbounded work on a small file)."""
    assert images.inspect(fx.jpeg_with_many_scans(64)).data.count(b"\xff\xda") == 64
    with pytest.raises(images.ImageRefused) as refused_:
        images.inspect(fx.jpeg_with_many_scans(65))
    assert refused_.value.message == images.SCANS_MESSAGE


@pytest.mark.srs("FR-CNT-23", "FR-SEC-1", scope="infrastructure")
def test_adobe_app14_is_cut_to_its_fixed_twelve_byte_form_and_any_other_app14_is_dropped():
    """Review B L-3. Mutation caught: copy the APP14 through verbatim (its trailing bytes would survive)."""
    out = images.inspect(fx.jpeg_with_long_adobe_app14()).data
    assert b"TRAILMARK" not in out and out.count(b"Adobe") == 1
    at = out.index(b"\xff\xee")
    assert out[at + 2 : at + 4] == b"\x00\x0e" and 0xEE in _markers(out)  # 2 + 12 bytes
    assert 0xEE not in _markers(images.inspect(fx.jpeg_with_foreign_app14()).data)
    assert b"FOREIGNMARK" not in images.inspect(fx.jpeg_with_foreign_app14()).data


@pytest.mark.srs("NFR-SEC-7", scope="infrastructure")
def test_multipart_is_offered_for_put_only_so_no_other_method_parses_an_upload_body():
    """Review B L-2: both parsers stay declared, but only PUT is given the multipart parser. The external
    signup (pre-existing) is left as it is.

    Mutation caught: remove `get_parsers` (an anonymous POST multipart body would be parsed before
    authentication, as the class attribute alone allows)."""
    for view_class in (SponsorLogoView, SpeakerPhotoView):
        for method, expected in (
            ("PUT", [MultiPartParser, JSONParser]),
            ("POST", [JSONParser]),
            ("PATCH", [JSONParser]),
            ("DELETE", [JSONParser]),
            ("GET", [JSONParser]),
        ):
            view = view_class()
            view.setup(RequestFactory().generic(method, "/api/admin/x"))
            assert [type(parser) for parser in view.get_parsers()] == expected, (view_class, method)


def test_a_multipart_post_to_the_logo_route_is_refused_and_no_upload_handler_runs(monkeypatch):
    called = []
    monkeypatch.setattr(MultiPartParser, "parse", lambda *args, **kwargs: called.append(1))
    client = admin_client()
    sponsor = _tier_sponsor(client)
    token = client.cookies["csrftoken"].value
    body = encode_multipart("BoUnDaRy", {"logo": SimpleUploadedFile("a.png", fx.png_plain(), "image/png")})
    for caller in (client, Client()):
        response = caller.generic(
            "POST",
            _logo_url(sponsor),
            body,
            content_type="multipart/form-data; boundary=BoUnDaRy",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code in (401, 403, 405, 415)
    assert called == [] and not ContentImage.objects.exists()
