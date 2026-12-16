"""4.9c groundwork: the checks on challenge evidence before anything is stored (plan section 5.4; CL-16)."""

from __future__ import annotations

import io

import pytest
from rest_framework.exceptions import Throttled

from apps.challenges import evidence
from apps.core.errors import ApiError
from apps.sidequest import ratelimit
from tests.content import test_content_images_fixtures as images

CAP = 1024 * 1024


def refused(parts, *, status=400, cap=CAP) -> ApiError:
    with pytest.raises(ApiError) as caught:
        evidence.validate_parts(parts, cap=cap)
    assert caught.value.status == status
    return caught.value


def test_one_to_three_images_come_back_without_their_metadata():
    photo = images.jpeg(head=(images.exif(orientation=6, gps=True),))
    checked = evidence.validate_parts([photo, images.png_with_text_and_exif(), images.png_plain()], cap=CAP)
    assert [item.ext for item in checked] == ["jpg", "png", "png"]
    stored = b"".join(item.data for item in checked)
    for mark in (b"GPSMARK", b"TEXTMARK", b"XMPMARK"):
        assert mark not in stored
    assert len(evidence.validate_parts([images.png_plain()], cap=CAP)) == 1


def test_count_empty_type_and_size_are_refused_as_a_whole():
    png = images.png_plain()
    refused([])
    refused([png] * 4)
    refused([png, b""])
    for other in (b"%PDF-1.7\n%synthetic", b"GIF89a" + b"\x00" * 20, b"plain text"):
        assert refused([png, other]).message == evidence.TYPE_MESSAGE
    refused([png[:-4]])  # damaged
    refused([png], status=413, cap=len(png) - 1)


def test_the_total_of_the_stored_bytes_is_capped(monkeypatch):
    png = images.png_plain()
    size = len(evidence.validate_parts([png], cap=CAP)[0].data)
    monkeypatch.setattr(evidence, "MAX_TOTAL_BYTES", 2 * size)
    assert len(evidence.validate_parts([png, png], cap=CAP)) == 2
    refused([png, png, png], status=413)


@pytest.mark.django_db
def test_the_cap_follows_the_setting_and_never_passes_five_mebibytes():
    from apps.sidequest.models import SideQuestSettings

    for configured, cap in ((2048, 2048), (50 * 1024 * 1024, 5 * 1024 * 1024)):
        SideQuestSettings.objects.filter(pk=1).update(evidence_max_bytes=configured)
        assert evidence.upload_cap_bytes() == cap


class Upload(io.BytesIO):
    read_limit = None

    def read(self, size=-1):
        self.read_limit = size
        return super().read(size)


@pytest.mark.django_db
def test_prepare_counts_one_upload_and_reads_no_further_than_the_cap(monkeypatch):
    counted = []
    monkeypatch.setattr(ratelimit, "enforce_participant_upload", counted.append)
    uploads = [Upload(images.png_plain()), Upload(images.png_plain())]
    assert len(evidence.prepare_upload(41, uploads)) == 2
    assert counted == [41]
    assert [u.read_limit for u in uploads] == [evidence.upload_cap_bytes() + 1] * 2
    with pytest.raises(ApiError):
        evidence.prepare_upload(41, [Upload(images.png_plain())] * 4)
    assert counted == [41, 41]  # a refused request still counts


@pytest.mark.django_db
def test_the_eleventh_upload_in_the_window_is_limited_across_both_uses():
    for _ in range(ratelimit.PARTICIPANT_UPLOAD_LIMIT):
        ratelimit.enforce_participant_upload(77)  # as the Mystery photo route counts
    with pytest.raises(Throttled):
        evidence.prepare_upload(77, [Upload(images.png_plain())])
