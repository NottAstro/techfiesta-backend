"""Receiving a result file safely (slice 4.8b; plan B.5 part 1; FR-SEC-1, AT-SEC-06, AT-SEC-14).

Two pieces, both for the import route only:

* `HeaderCsrfAuthentication`: the project's CSRF-enforcing session authentication with ONE difference.
  Django's
  CSRF check reads `request.POST` first (the form-field token), which would parse a multipart body in the
  authentication step, before the role is judged and before any upload handler is installed. Here the check is
  given a request whose form POST is empty, so it reads the `X-CSRFToken` header and never touches the body.
  The check itself is unchanged and still fails closed.
* `CappedUploadHandler`: counts the bytes as they arrive and stops the upload at `limit + 1` bytes, so an
  oversized body is never read in full (the `Content-Length` header is a hint only). It accepts exactly one
  file part named `file`, spools it into a temporary file and keeps nothing on disk beyond that.
"""

from __future__ import annotations

import tempfile

from django.core.files.uploadedfile import UploadedFile
from django.core.files.uploadhandler import FileUploadHandler, SkipFile, StopUpload
from django.http import QueryDict
from rest_framework import exceptions
from rest_framework.authentication import CSRFCheck

from apps.accounts.authentication import CSRF_FAILED, CsrfEnforcingSessionAuthentication

SPOOL_MEMORY = 1024 * 1024
FILE_FIELD = "file"
ENVELOPE_ALLOWANCE = 64 * 1024  # a multipart body wraps the file in headers and boundaries


class _HeaderOnlyRequest:
    """The request as the CSRF check sees it: an empty form POST, everything else the real request."""

    def __init__(self, request) -> None:
        object.__setattr__(self, "_wrapped", request)

    @property
    def POST(self) -> QueryDict:
        return QueryDict("")

    def __getattr__(self, name):
        return getattr(self._wrapped, name)

    def __setattr__(self, name, value) -> None:
        setattr(self._wrapped, name, value)


class HeaderCsrfAuthentication(CsrfEnforcingSessionAuthentication):
    def enforce_csrf(self, request):
        check = CSRFCheck(lambda _request: None)
        check.process_request(request)  # reads the CSRF cookie into request.META
        if check.process_view(_HeaderOnlyRequest(request), None, (), {}):
            raise exceptions.PermissionDenied(CSRF_FAILED)


class CappedUploadHandler(FileUploadHandler):
    """One `file` part, at most `limit` bytes. `exceeded` is set when the cap stopped the stream, `bad_shape`
    when a second file part or a file under another field name was sent."""

    chunk_size = 64 * 1024

    def __init__(self, request, limit: int) -> None:
        super().__init__(request)
        self.limit = limit
        self.received = 0  # the bytes counted; proves the stream stopped at the cap
        self.exceeded = False
        self.bad_shape = False
        self.files_seen = 0
        self._spool = None
        self._name = ""
        self._content_type = ""

    def new_file(
        self, field_name, file_name, content_type, content_length, charset=None, content_type_extra=None
    ):
        super().new_file(field_name, file_name, content_type, content_length, charset, content_type_extra)
        self.files_seen += 1
        if field_name != FILE_FIELD or self.files_seen > 1:
            self.bad_shape = True
            raise SkipFile  # the part's bytes are skipped, never stored
        self._name = file_name or ""
        self._content_type = content_type or ""
        self._spool = tempfile.SpooledTemporaryFile(max_size=SPOOL_MEMORY)  # noqa: SIM115

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > self.limit:
            self.exceeded = True
            self.close()
            raise StopUpload(connection_reset=True)
        self._spool.write(raw_data)
        return None  # handled: no other handler sees it

    def file_complete(self, file_size):
        if self._spool is None:
            return None
        self._spool.seek(0)
        return UploadedFile(self._spool, self._name, self._content_type, file_size, self.charset)

    def upload_interrupted(self) -> None:
        self.close()

    def close(self) -> None:
        if self._spool is not None:
            self._spool.close()
            self._spool = None
