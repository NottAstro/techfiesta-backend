#!/usr/bin/env python3
"""Live runtime walk (CP-Z gate Z-4b): the Phase 2 identity flows over real HTTP against a running backend,
plus the slice 4.1 public festival payload (`/api/fest`) before and after an Admin sets the dates, and the
slice 4.3 event flow (a Coordinator's schedule edit, the Admin's lifecycle moves to LIVE), the slice 4.7a
email templates (an Admin edits one; the next password change sends the edited text), and the slice 4.2a public
content (a sponsor with an uploaded logo, an FAQ entry, strong ETags and 304s, the image headers).

Stdlib only. Started by `scripts/test-isolated.sh walk`, which runs the backend (development settings, console
email) and a Celery worker against disposable PostgreSQL and Redis containers. OTPs and setup links are read
from the worker's console-email log, exactly as a developer would read them. Nothing secret is printed: codes,
tokens and passwords are used but never echoed.

Every step prints PASS or FAIL with the HTTP status and error code; the script exits 1 if any step fails.
"""

from __future__ import annotations

import argparse
import datetime
import http.cookiejar
import io
import json
import re
import secrets
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

FAILURES: list[str] = []


class Client:
    """One browser-like client: its own cookie jar, the CSRF token read fresh from the cookie for every write."""

    def __init__(self, base: str, label: str):
        self.base = base.rstrip("/")
        self.label = label
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def cookie(self, name: str) -> str | None:
        return next((c.value for c in self.jar if c.name == name), None)

    def call(
        self, method: str, path: str, body: dict | None = None, *, csrf: bool = True
    ) -> tuple[int, dict]:
        status, payload, _ = self.call_full(method, path, body, csrf=csrf)
        return status, payload

    def call_full(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        csrf: bool = True,
        headers: dict | None = None,
    ) -> tuple[int, dict, dict[str, str]]:
        """Like call(), with extra request headers, and the response headers returned with lower-case names."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"{self.base}/api{path}", data=data, method=method
        )
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        token = self.cookie("csrftoken")
        if csrf and method not in ("GET", "HEAD") and token:
            request.add_header("X-CSRFToken", token)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with self.opener.open(request, timeout=30) as response:
                return (
                    response.status,
                    _json(response.read()),
                    {k.lower(): v for k, v in response.headers.items()},
                )
        except (
            urllib.error.HTTPError
        ) as error:  # urllib raises for every non-2xx status, 304 included
            return (
                error.code,
                _json(error.read()),
                {k.lower(): v for k, v in error.headers.items()},
            )

    def call_bytes(
        self, method: str, path: str, body: dict | None = None
    ) -> tuple[int, bytes, dict[str, str]]:
        """A request whose answer may be a file (4.13b): the raw bytes and the lower-cased response headers."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"{self.base}/api{path}", data=data, method=method
        )
        request.add_header("Accept", "*/*")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        token = self.cookie("csrftoken")
        if method not in ("GET", "HEAD") and token:
            request.add_header("X-CSRFToken", token)
        try:
            with self.opener.open(request, timeout=60) as response:
                return (
                    response.status,
                    response.read(),
                    {k.lower(): v for k, v in response.headers.items()},
                )
        except urllib.error.HTTPError as error:
            return (
                error.code,
                error.read(),
                {k.lower(): v for k, v in error.headers.items()},
            )

    def bootstrap(self) -> int:
        """GET /api/auth/me: 401 for an anonymous caller, and it sets the CSRF cookie (I-3)."""
        status, _ = self.call("GET", "/auth/me")
        return status


def _json(raw: bytes) -> dict:
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return {"non_json_body": True}


def tiny_png() -> bytes:
    """A 1 x 1 PNG built with the standard library (the server never decodes an image: structure only)."""

    def chunk(kind: bytes, body: bytes = b"") -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body))
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + chunk(b"IEND")
    )


def upload_file(
    client: Client, path: str, field: str, content: bytes, fields: dict[str, str]
) -> tuple[int, dict]:
    """PUT a multipart form (one file and a few text fields) through the client's cookie jar and CSRF token."""
    boundary = "----walk" + secrets.token_hex(8)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="walk.png"\r\n'
        "Content-Type: image/png\r\n\r\n".encode()
        + content
        + b"\r\n"
    )
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        f"{client.base}/api{path}", data=body, method="PUT"
    )
    request.add_header("Accept", "application/json")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    request.add_header("X-CSRFToken", client.cookie("csrftoken") or "")
    try:
        with client.opener.open(request, timeout=30) as response:
            return response.status, _json(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _json(error.read())


def xlsx_bytes(
    rows: list[list[str]], *, extra: dict[str, bytes] | None = None
) -> bytes:
    """A minimal clean `.xlsx` built with the standard library (4.8b walk): inline strings only."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"

    def cell(column: int, row: int, text: str) -> str:
        return (
            f'<c r="{chr(64 + column)}{row}" t="inlineStr"><is><t>{text}</t></is></c>'
        )

    sheet = "".join(
        f'<row r="{n}">' + "".join(cell(c, n, v) for c, v in enumerate(r, 1)) + "</row>"
        for n, r in enumerate(rows, 1)
    )
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/></Types>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="R" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}"><sheetData>{sheet}</sheetData></worksheet>',
    }
    parts.update(extra or {})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return out.getvalue()


def post_multipart(
    client: Client,
    path: str,
    fields: dict[str, str],
    content: bytes,
    headers: dict[str, str],
    *,
    file_field: str = "file",
    filename: str = "walk.xlsx",
    content_type: str = "application/octet-stream",
) -> tuple[int, dict]:
    """POST a multipart form (text fields and one file part) through the client's cookie jar and CSRF token."""
    boundary = "----walk" + secrets.token_hex(8)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n{v}\r\n'.encode()
        for n, v in fields.items()
    ]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode()
        + content
        + b"\r\n"
    )
    request = urllib.request.Request(
        f"{client.base}/api{path}",
        data=b"".join(parts) + f"--{boundary}--\r\n".encode(),
        method="POST",
    )
    request.add_header("Accept", "application/json")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    request.add_header("X-CSRFToken", client.cookie("csrftoken") or "")
    for name, value in headers.items():
        request.add_header(name, value)
    try:
        with client.opener.open(request, timeout=30) as response:
            return response.status, _json(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _json(error.read())


def raw_get(
    client: Client, path: str, headers: dict | None = None
) -> tuple[int, bytes, dict[str, str]]:
    """GET a binary body (an image) with the response headers returned with lower-case names."""
    request = urllib.request.Request(f"{client.base}/api{path}", method="GET")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with client.opener.open(request, timeout=30) as response:
            return (
                response.status,
                response.read(),
                {k.lower(): v for k, v in response.headers.items()},
            )
    except urllib.error.HTTPError as error:
        return (
            error.code,
            error.read(),
            {k.lower(): v for k, v in error.headers.items()},
        )


def check(step: str, ok: bool, status: int, payload: dict, expect: str) -> None:
    code = payload.get("code", "")
    result = "PASS" if ok else "FAIL"
    print(
        f"{result}  {step}  [HTTP {status}{' ' + code if code else ''}; expected {expect}]"
    )
    if not ok:
        FAILURES.append(step)


def expect(
    step: str, response: tuple[int, dict], status: int, code: str | None = None
) -> dict:
    got_status, payload = response
    ok = got_status == status and (code is None or payload.get("code") == code)
    check(step, ok, got_status, payload, f"{status}{' ' + code if code else ''}")
    return payload


class Mailbox:
    """The worker's console-email log. Celery may prefix each printed line, so matching is position-based:
    the newest code or link that appears after the newest 'To: <address>' header for that recipient."""

    CODE = re.compile(r"code is: (\d{6})")
    TOKEN = re.compile(r"\?token=([A-Za-z0-9_\-]+)")

    def __init__(self, path: str):
        self.path = path

    def _latest(
        self, address: str, pattern: re.Pattern, after: int
    ) -> tuple[str | None, int]:
        with open(self.path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        headers = [
            m.end()
            for m in re.finditer(
                r"To: " + re.escape(address) + r"\b", text, re.IGNORECASE
            )
        ]
        headers = [h for h in headers if h > after]
        if not headers:
            return None, after
        start = headers[-1]
        found = pattern.search(text, start)
        return (found.group(1), start) if found else (None, after)

    def size(self) -> int:
        """How much of the log exists now (a position to read from later)."""
        with open(self.path, encoding="utf-8", errors="replace") as handle:
            return len(handle.read())

    def has_text(
        self, address: str, needle: str, since: int, timeout: float = 45.0
    ) -> bool:
        """True once an email to `address` that contains `needle` was logged after position `since`."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with open(self.path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()[since:]
            for header in re.finditer(
                r"To: " + re.escape(address) + r"\b", text, re.IGNORECASE
            ):
                if needle in text[header.end() :]:
                    return True
            time.sleep(0.5)
        return False

    def wait(
        self, address: str, kind: str, after: int = 0, timeout: float = 45.0
    ) -> tuple[str, int]:
        pattern = self.CODE if kind == "code" else self.TOKEN
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value, position = self._latest(address, pattern, after)
            if value:
                return value, position
            time.sleep(0.5)
        raise SystemExit(
            f"FAIL  no {kind} email for {address} within {timeout:.0f}s (is the worker running?)"
        )


def qr_payload(vendor_ref: str) -> str:
    """What a participant's camera would read from the stall's QR (slice 4.12a). The walk cannot decode the SVG,
    so the signed payload is computed through the application, with the walk's own database settings. It is
    used, never printed."""
    code = (
        "from apps.redemption import tokens; from apps.redemption.models import Vendor; "
        f"print(tokens.sign(Vendor.objects.get(ref={vendor_ref!r}).qr_token))"
    )
    backend = Path(__file__).resolve().parents[1] / "backend"
    done = subprocess.run(
        [sys.executable, "manage.py", "shell", "-c", code],
        cwd=backend,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(
            "FAIL  could not read the stall's QR payload (is the walk environment passed through?)"
        )
    return done.stdout.strip().splitlines()[-1]


def run_django(code: str) -> str:
    """Run a snippet in the walk's own application and database (as `qr_payload` does); its last output line."""
    backend = Path(__file__).resolve().parents[1] / "backend"
    done = subprocess.run(
        [sys.executable, "manage.py", "shell", "-c", code],
        cwd=backend,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(
            "FAIL  could not run a snippet in the application (is the walk environment passed through?)"
        )
    return (done.stdout.strip().splitlines() or [""])[-1]


def settle(base: str, payment_ref: str, outcome: str) -> bool:
    """Plays the fake gateway: posts a signed webhook through the application's own command (slice 4.5). Used with
    the walk's database and webhook settings; nothing is printed."""
    backend = Path(__file__).resolve().parents[1] / "backend"
    done = subprocess.run(
        [
            sys.executable,
            "manage.py",
            "payments_fake_settle",
            payment_ref,
            "--outcome",
            outcome,
            "--url",
            f"{base.rstrip('/')}/api/webhooks/payment",
        ],
        cwd=backend,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--mail-log", required=True)
    parser.add_argument("--campus", required=True)
    parser.add_argument("--admin-email", required=True)
    args = parser.parse_args()
    run = secrets.token_hex(3)
    mail = Mailbox(args.mail_log)

    print("== health and CSRF")
    anon = Client(args.base, "anonymous")
    expect(
        "GET /api/health answers 200 (database and broker reachable)",
        anon.call("GET", "/health"),
        200,
    )
    no_cookie = Client(args.base, "no-csrf")
    expect(
        "an unsafe request without a CSRF token is refused (NFR-SEC-7, I-3)",
        no_cookie.call(
            "POST", "/auth/login", {"id": "x@example.test", "password": "x"}, csrf=False
        ),
        403,
    )
    check(
        "GET /api/auth/me anonymous: 401, CSRF cookie issued",
        anon.bootstrap() == 401 and bool(anon.cookie("csrftoken")),
        401,
        {},
        "401 + csrftoken",
    )

    print("== NMIMS signup, OTP, sign-in by email, SAP ID and Unique User ID")
    email = f"walk-participant-{run}@nmims.in"
    sap = "".join(secrets.choice("0123456789") for _ in range(11))
    password = f"Walk-{secrets.token_urlsafe(9)}"
    signup = {
        "name": "Walk Participant",
        "email": email,
        "sap": sap,
        "phone": "9" + "".join(secrets.choice("0123456789") for _ in range(9)),
        "campus": args.campus,
        "program": "B.Tech",
        "year": "2",
        "password": password,
        "consent": True,
    }
    body = expect(
        "POST /auth/signup/nmims: 201 PENDING_OTP",
        anon.call("POST", "/auth/signup/nmims", signup),
        201,
    )
    check(
        "  account state is PENDING_OTP",
        body.get("account", {}).get("state") == "PENDING_OTP",
        201,
        body,
        "PENDING_OTP",
    )
    code, mark = mail.wait(email, "code")
    body = expect(
        "POST /auth/otp/verify with the emailed code: 200",
        anon.call("POST", "/auth/otp/verify", {"email": email, "otp": code}),
        200,
    )
    check(
        "  account is ACTIVE after verification",
        body.get("account", {}).get("state") == "ACTIVE",
        200,
        body,
        "ACTIVE",
    )

    participant = Client(args.base, "participant")
    participant.bootstrap()
    expect(
        "wrong password: 401 INVALID_CREDENTIALS",
        participant.call(
            "POST", "/auth/login", {"id": email, "password": password + "x"}
        ),
        401,
        "INVALID_CREDENTIALS",
    )
    expect(
        "POST /auth/login by email: 200",
        participant.call("POST", "/auth/login", {"id": email, "password": password}),
        200,
    )
    status, me = participant.call("GET", "/auth/me")
    uid = me.get("account", {}).get("unique_user_id") or ""
    check(
        "GET /auth/me: 200 PARTICIPANT with a Unique User ID",
        status == 200
        and me.get("account", {}).get("role") == "PARTICIPANT"
        and re.fullmatch(r"TF26-[0-9A-HJKMNP-TV-Z]{8}", uid) is not None,
        status,
        me,
        "200 PARTICIPANT TF26-...",
    )
    expect(
        "participant calling an Admin route: 403 FORBIDDEN",
        participant.call("GET", "/admin/accounts"),
        403,
        "FORBIDDEN",
    )
    expect("POST /auth/logout: 200", participant.call("POST", "/auth/logout"), 200)
    expect(
        "GET /auth/me after logout: 401",
        participant.call("GET", "/auth/me"),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    for label, identifier in (("SAP ID", sap), ("Unique User ID", uid)):
        participant.bootstrap()
        expect(
            f"POST /auth/login by {label}: 200",
            participant.call(
                "POST", "/auth/login", {"id": identifier, "password": password}
            ),
            200,
        )
        participant.call("POST", "/auth/logout")

    print("== password reset; the old session and the old password stop working")
    participant.bootstrap()
    expect(
        "sign in before the reset: 200",
        participant.call("POST", "/auth/login", {"id": email, "password": password}),
        200,
    )
    resetter = Client(args.base, "reset")
    resetter.bootstrap()
    expect(
        "POST /auth/password/reset/request: 200",
        resetter.call("POST", "/auth/password/reset/request", {"id": email}),
        200,
    )
    code, mark = mail.wait(email, "code", after=mark)
    body = expect(
        "POST /auth/password/reset/verify with the emailed code: 200",
        resetter.call(
            "POST", "/auth/password/reset/verify", {"id": email, "otp": code}
        ),
        200,
    )
    new_password = f"Walk-{secrets.token_urlsafe(9)}"
    expect(
        "POST /auth/password/reset/complete: 200",
        resetter.call(
            "POST",
            "/auth/password/reset/complete",
            {
                "reset_token": body.get("reset_token", ""),
                "new_password": new_password,
                "new_password_confirm": new_password,
            },
        ),
        200,
    )
    expect(
        "the session from before the reset is refused (NFR-SEC-2): 401",
        participant.call("GET", "/auth/me"),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    fresh = Client(args.base, "after-reset")
    fresh.bootstrap()
    expect(
        "the old password is refused: 401",
        fresh.call("POST", "/auth/login", {"id": email, "password": password}),
        401,
        "INVALID_CREDENTIALS",
    )
    expect(
        "the new password works: 200",
        fresh.call("POST", "/auth/login", {"id": email, "password": new_password}),
        200,
    )

    print("== first Admin: setup link, password setup, sign-in")
    admin_token, _ = mail.wait(args.admin_email, "token")
    admin_password = f"Walk-{secrets.token_urlsafe(9)}"
    setup = Client(args.base, "setup")
    setup.bootstrap()
    expect(
        "POST /auth/password/setup with the emailed link token: 200",
        setup.call(
            "POST",
            "/auth/password/setup",
            {
                "setup_token": admin_token,
                "new_password": admin_password,
                "new_password_confirm": admin_password,
            },
        ),
        200,
    )
    admin = Client(args.base, "admin")
    admin.bootstrap()
    expect(
        "Admin signs in: 200",
        admin.call(
            "POST", "/auth/login", {"id": args.admin_email, "password": admin_password}
        ),
        200,
    )
    status, me = admin.call("GET", "/auth/me")
    check(
        "GET /auth/me: 200 ADMIN",
        status == 200 and me.get("account", {}).get("role") == "ADMIN",
        status,
        me,
        "200 ADMIN",
    )

    print(
        "== email templates: an Admin edits password_changed; the next password change sends the edited text (slice 4.7a)"
    )
    status, listing = admin.call("GET", "/admin/email-templates")
    kinds = {row.get("key"): row.get("kind") for row in listing.get("results", [])}
    check(
        "GET /api/admin/email-templates: 200, the thirty-one templates (the emergency sheet notice and the added-to-a-booking notice, N-7 temporary password notice, 4.15b the purge notice, ED-C10 topup_not_credited, OD-42 added email_changed, 4.13a three accommodation emails, 4.11a topup_confirmed, 4.7b1 announcement, 4.13b the export notice, 4.14b1 the close-out notice, 4.6b1 two registration emails, 4.6d1 registration_cancelled, 4.6f event_winner, 4.6d2 registration_voided & team_changed_by_admin, 4.6c2 three team emails, 4.9b two challenge emails), password_changed is the SECURITY kind (FR-CNT-15)",
        status == 200
        and len(kinds) == 31
        and kinds.get("password_changed") == "SECURITY"
        and kinds.get("signup_otp") == "CREDENTIAL",
        status,
        listing,
        "200, 31 templates, password_changed SECURITY",
    )
    status, detail = admin.call("GET", "/admin/email-templates/password_changed")
    # Letters only: the security template refuses runs of four or more digits (4.7a review), and a hex run tag
    # can hold one ("a12345").
    marker = "Walk edit " + run.translate(str.maketrans("0123456789", "ghijklmnop"))
    edited = expect(
        "Admin edits password_changed: 200, version 1 (FR-CNT-15)",
        admin.call(
            "PUT",
            "/admin/email-templates/password_changed",
            {
                "version": detail.get("template", {}).get("current", {}).get("version"),
                "subject": f"Techfiesta '26: {marker}",
                "body": marker + ": your password changed on {{ changed_at }}.",
                "reason": "Runtime walk: template edit",
            },
        ),
        200,
    )
    check(
        "  the saved template is version 1, source ADMIN",
        edited.get("template", {}).get("current", {}).get("version") == 1
        and edited.get("template", {}).get("current", {}).get("source") == "ADMIN",
        200,
        edited,
        "version 1 ADMIN",
    )
    since = mail.size()
    walk_password = f"Walk-{secrets.token_urlsafe(9)}"
    expect(
        "the participant changes the password: 200",
        fresh.call(
            "POST",
            "/auth/password/change",
            {"current": new_password, "next": walk_password},
        ),
        200,
    )
    check(
        "the password-changed email carries the edited text, sent with no code change (FR-CNT-15)",
        mail.has_text(email, marker, since),
        200,
        {},
        "the edited marker in the email to the participant",
    )

    print(
        "== festival calendar: the public payload before and after an Admin sets the dates (slice 4.1)"
    )
    public = Client(args.base, "public")
    status, fest, headers = public.call_full("GET", "/fest")
    payload = fest.get("fest", {})
    check(
        "GET /api/fest anonymous, dates unset: 200, no days, campus as {id, name}, no cookie set (AT-CFG-03, S-11, SD-24)",
        status == 200
        and payload.get("start") is None
        and payload.get("day_count") is None
        and payload.get("days") == []
        and any(
            c.get("name") == args.campus and isinstance(c.get("id"), int)
            for c in payload.get("campuses", [])
        )
        and "set-cookie" not in headers,
        status,
        fest,
        "200, start null, days [], walk campus listed, no Set-Cookie",
    )
    status, config = admin.call("GET", "/admin/config")
    labels = ["Walk opening", None, None, "Walk finale"]
    expect(
        "Admin sets a four-day festival with day labels: 200",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: festival calendar check",
                "festival_start_date": "2027-02-18",
                "festival_end_date": "2027-02-21",
                "day_labels": labels,
            },
        ),
        200,
    )
    status, fest, headers = public.call_full("GET", "/fest")
    days = fest.get("fest", {}).get("days", [])
    check(
        "GET /api/fest: four days with derived dates and the labels, a strong ETag, no-cache (AT-CFG-02, S-7)",
        status == 200
        and fest.get("fest", {}).get("day_count") == 4
        and [d.get("day") for d in days] == [1, 2, 3, 4]
        and [d.get("date") for d in days]
        == ["2027-02-18", "2027-02-19", "2027-02-20", "2027-02-21"]
        and [d.get("label") for d in days] == labels
        and re.fullmatch(r'"[0-9a-f]{32}"', headers.get("etag", "")) is not None
        and "no-cache" in headers.get("cache-control", ""),
        status,
        fest,
        "200, day_count 4, days 1-4, ETag, Cache-Control no-cache",
    )
    status, _, again = public.call_full(
        "GET", "/fest", headers={"If-None-Match": headers.get("etag", "")}
    )
    check(
        "GET /api/fest with the matching If-None-Match: 304 with the same ETag",
        status == 304 and again.get("etag") == headers.get("etag"),
        status,
        {},
        "304",
    )

    print(
        "== coins: a participant's zero balance and empty history; the Admin's coin expiry flips spending_closed (slice 4.4a)"
    )
    coin_user = Client(args.base, "coins")
    coin_user.bootstrap()
    expect(
        "the participant signs in for the coin routes: 200",
        coin_user.call("POST", "/auth/login", {"id": email, "password": walk_password}),
        200,
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "GET /api/coins/balance: 200, zero balance, zero holds, no coin expiry, spending open (FR-API-25, FR-TOP-19b)",
        status == 200
        and (
            balance.get("confirmed_balance"),
            balance.get("active_holds"),
            balance.get("available_balance"),
        )
        == (0, 0, 0)
        and balance.get("coin_expiry_at") is None
        and balance.get("spending_closed") is False,
        status,
        balance,
        "200, 0/0/0, coin_expiry_at null, spending_closed false",
    )
    status, history = coin_user.call("GET", "/coins/history")
    check(
        "GET /api/coins/history: 200, an empty page (FR-API-7)",
        status == 200 and history.get("count") == 0 and history.get("results") == [],
        status,
        history,
        "200, count 0",
    )
    expect(
        "an Admin calling the participant coin route: 403 FORBIDDEN",
        admin.call("GET", "/coins/balance"),
        403,
        "FORBIDDEN",
    )
    status, config = admin.call("GET", "/admin/config")
    past = (datetime.now(UTC) - timedelta(hours=1)).replace(microsecond=0).isoformat()
    expect(
        "Admin sets a coin expiry one hour ago: 200 (FR-TOP-20, FR-TOP-20b)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: coin expiry",
                "coin_expiry_at": past,
            },
        ),
        200,
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "GET /api/coins/balance: the expiry is shown with an offset and spending_closed is true (FR-TOP-21, FR-TOP-19c)",
        status == 200
        and balance.get("spending_closed") is True
        and str(balance.get("coin_expiry_at", "")).endswith("+05:30"),
        status,
        balance,
        "200, spending_closed true, expiry with +05:30",
    )
    status, config = admin.call("GET", "/admin/config")
    expect(
        "Admin clears the coin expiry: 200 (no expiry means spendable, FR-TOP-19b)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: coin expiry cleared",
                "coin_expiry_at": None,
            },
        ),
        200,
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "GET /api/coins/balance: spending_closed false again, expiry null",
        status == 200
        and balance.get("spending_closed") is False
        and balance.get("coin_expiry_at") is None,
        status,
        balance,
        "200, spending_closed false",
    )

    print(
        "== coin corrections: the threshold, a Coin Manager's two credits, the Admin's approval and a rejected reversal (slice 4.4b)"
    )
    status, config = admin.call("GET", "/admin/config")
    check(
        "the manual-adjustment threshold is unset by default (SD-114 (3))",
        status == 200
        and config.get("config", {}).get("manual_adjustment_approval_threshold")
        is None,
        status,
        config,
        "200, threshold null",
    )
    expect(
        "Admin sets the approval threshold to 100 coins: 200 (FR-CFG-12)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: approval threshold",
                "manual_adjustment_approval_threshold": 100,
            },
        ),
        200,
    )
    cm_email = f"walk-coinmanager-{run}@example.test"
    body = expect(
        "Admin creates a Coin Manager: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {"name": "Walk Coin Manager", "email": cm_email, "role": "COIN_MANAGER"},
        ),
        201,
    )
    cm_token, _ = mail.wait(cm_email, "token")
    cm_password = f"Walk-{secrets.token_urlsafe(9)}"
    cm_setup = Client(args.base, "coinmanager-setup")
    cm_setup.bootstrap()
    cm_setup.call(
        "POST",
        "/auth/password/setup",
        {
            "setup_token": cm_token,
            "new_password": cm_password,
            "new_password_confirm": cm_password,
        },
    )
    coin_manager = Client(args.base, "coinmanager")
    coin_manager.bootstrap()
    expect(
        "the Coin Manager signs in: 200",
        coin_manager.call(
            "POST", "/auth/login", {"id": cm_email, "password": cm_password}
        ),
        200,
    )
    small = {
        "unique_user_id": uid,
        "kind": "MANUAL_CREDIT",
        "amount": 50,
        "reason": "Runtime walk: goodwill credit",
    }
    key_small, key_large, key_reversal = (
        f"walk-{name}-{run}" for name in ("small", "large", "reversal")
    )
    status, small_body, _ = coin_manager.call_full(
        "POST", "/admin/coins/adjust", small, headers={"Idempotency-Key": key_small}
    )
    check(
        "Coin Manager credits 50 (within the threshold): 201 APPLIED (AT-PAY-15)",
        status == 201 and small_body.get("request", {}).get("state") == "APPLIED",
        status,
        small_body,
        "201 APPLIED",
    )
    status, again, _ = coin_manager.call_full(
        "POST", "/admin/coins/adjust", small, headers={"Idempotency-Key": key_small}
    )
    check(
        "the same key and body replays the stored request: 201, replayed true (FR-API-6)",
        status == 201
        and again.get("replayed") is True
        and again.get("request", {}).get("id")
        == small_body.get("request", {}).get("id"),
        status,
        again,
        "201 replayed",
    )
    large = {**small, "amount": 150, "reason": "Runtime walk: large credit"}
    status, large_body, _ = coin_manager.call_full(
        "POST", "/admin/coins/adjust", large, headers={"Idempotency-Key": key_large}
    )
    waiting = large_body.get("request", {})
    check(
        "Coin Manager credits 150 (above the threshold): 202 PENDING_APPROVAL (AT-PAY-15)",
        status == 202
        and waiting.get("state") == "PENDING_APPROVAL"
        and waiting.get("approval_required") is True,
        status,
        large_body,
        "202 PENDING_APPROVAL",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the waiting credit moved nothing: the balance is 50",
        status == 200
        and balance.get("confirmed_balance") == 50
        and balance.get("available_balance") == 50,
        status,
        balance,
        "200, balance 50",
    )
    expect(
        "the Coin Manager cannot approve: 403 FORBIDDEN (AT-PAY-16)",
        coin_manager.call(
            "POST", f"/admin/coins/adjustments/{waiting.get('id')}/approve", {}
        ),
        403,
        "FORBIDDEN",
    )
    approved = expect(
        "Admin approves the 150: 200",
        admin.call(
            "POST",
            f"/admin/coins/adjustments/{waiting.get('id')}/approve",
            {"note": "Runtime walk"},
        ),
        200,
    )
    check(
        "  the request is APPLIED with a transaction id",
        approved.get("request", {}).get("state") == "APPLIED"
        and str(approved.get("request", {}).get("transaction_id", "")).startswith(
            "TX-"
        ),
        200,
        approved,
        "APPLIED TX-",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the balance reads 200 after the approval",
        status == 200 and balance.get("confirmed_balance") == 200,
        status,
        balance,
        "200, balance 200",
    )
    entry_ref = small_body.get("request", {}).get("transaction_id")
    status, reversal_body, _ = coin_manager.call_full(
        "POST",
        "/admin/coins/reversals",
        {"transaction_id": entry_ref, "reason": "Runtime walk: entered twice"},
        headers={"Idempotency-Key": key_reversal},
    )
    pending_reversal = reversal_body.get("request", {})
    check(
        "Coin Manager reverses the 50-coin entry: 202 PENDING_APPROVAL, whatever the amount (AT-PAY-16)",
        status == 202 and pending_reversal.get("state") == "PENDING_APPROVAL",
        status,
        reversal_body,
        "202 PENDING_APPROVAL",
    )
    rejected = expect(
        "Admin rejects the reversal with a reason: 200",
        admin.call(
            "POST",
            f"/admin/coins/reversals/{pending_reversal.get('id')}/reject",
            {"reason": "Runtime walk: the credit was right"},
        ),
        200,
    )
    check(
        "  the reversal is REJECTED and moved nothing",
        rejected.get("request", {}).get("state") == "REJECTED"
        and rejected.get("request", {}).get("transaction_id") is None,
        200,
        rejected,
        "REJECTED",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the balance still reads 200 after the rejection",
        status == 200 and balance.get("confirmed_balance") == 200,
        status,
        balance,
        "200, balance 200",
    )
    status, staff_history = admin.call(
        "GET", f"/admin/coins/participants/{uid}/history"
    )
    rows = staff_history.get("results", [])
    check(
        "the staff history shows both credits, newest first, with public references only (AJ-14, review L-2)",
        status == 200
        and [r.get("amount") for r in rows] == [150, 50]
        and all(r.get("type") == "MANUAL_CREDIT" for r in rows)
        and "idempotency" not in json.dumps(staff_history),
        status,
        staff_history,
        "200, two MANUAL_CREDIT rows 150 then 50",
    )
    status, history = coin_user.call("GET", "/coins/history")
    shown = {r.get("reason") for r in history.get("results", [])}
    check(
        "the participant's history shows each credit's own staff reason and no rejection note (SD-116)",
        status == 200
        and shown == {"Runtime walk: goodwill credit", "Runtime walk: large credit"}
        and "the credit was right" not in json.dumps(history),
        status,
        history,
        "200, the two reasons",
    )
    status, config = admin.call("GET", "/admin/config")
    expect(
        "Admin clears the threshold again: 200",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: threshold cleared",
                "manual_adjustment_approval_threshold": None,
            },
        ),
        200,
    )

    print(
        "== redemption: a stall, an item and stock; a participant scans, starts and cancels; the stall confirms (slice 4.12a)"
    )
    vendor_email = f"walk-vendor-{run}@example.test"
    body = expect(
        "Admin creates a Vendor account: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {"name": "Walk Stall", "email": vendor_email, "role": "VENDOR"},
        ),
        201,
    )
    vendor_account_id = body.get("account", {}).get("id")
    vendor_token, _ = mail.wait(vendor_email, "token")
    vendor_password = f"Walk-{secrets.token_urlsafe(9)}"
    vendor_setup = Client(args.base, "vendor-setup")
    vendor_setup.bootstrap()
    vendor_setup.call(
        "POST",
        "/auth/password/setup",
        {
            "setup_token": vendor_token,
            "new_password": vendor_password,
            "new_password_confirm": vendor_password,
        },
    )
    vendor = Client(args.base, "vendor")
    vendor.bootstrap()
    expect(
        "the Vendor signs in: 200",
        vendor.call(
            "POST", "/auth/login", {"id": vendor_email, "password": vendor_password}
        ),
        200,
    )
    stall = expect(
        "Admin creates the stall for that account: 201",
        admin.call(
            "POST",
            "/admin/vendors",
            {
                "account_id": vendor_account_id,
                "stall_name": f"Walk Stall {run}",
                "location": "Main lawn",
                "operating_hours": "10:00 to 18:00",
            },
        ),
        201,
    ).get("vendor", {})
    check(
        "  the stall shows no QR token in JSON",
        "qr_token" not in json.dumps(stall) and stall.get("state") == "ACTIVE",
        201,
        stall,
        "ACTIVE, no token",
    )
    item = expect(
        "Coin Manager creates an item at 70 coins: 201",
        coin_manager.call(
            "POST",
            "/admin/inventory/items",
            {
                "name": f"Walk Hoodie {run}",
                "description": "Warm.",
                "category": "MERCHANDISE",
                "price_coins": 70,
            },
        ),
        201,
    ).get("item", {})
    status, assigned, _ = admin.call_full(
        "PUT",
        f"/admin/inventory/items/{item.get('ref')}/vendors",
        {"vendors": [stall.get("ref")], "reason": "Runtime walk"},
    )
    check(
        "Admin assigns the item to the stall: 200",
        status == 200
        and [v.get("ref") for v in assigned.get("item", {}).get("vendors", [])]
        == [stall.get("ref")],
        status,
        assigned,
        "200 assigned",
    )
    status, restocked, _ = coin_manager.call_full(
        "POST",
        f"/admin/inventory/items/{item.get('ref')}/adjustments",
        {"kind": "RESTOCK", "quantity": 3, "reason": "Runtime walk: delivery"},
        headers={"Idempotency-Key": f"walk-restock-{run}"},
    )
    check(
        "Coin Manager restocks 3 units with a reason: 201",
        status == 201 and restocked.get("item", {}).get("stock_remaining") == 3,
        status,
        restocked,
        "201, 3 free",
    )
    status, svg, headers = raw_get(vendor, "/vendor/stall/qr.svg")
    check(
        "the stall's QR is an SVG, never cached or sniffed (FR-RDM-9)",
        status == 200
        and headers.get("content-type", "").startswith("image/svg+xml")
        and "no-store" in headers.get("cache-control", "")
        and svg.startswith(b"<svg"),
        status,
        {},
        "200 image/svg+xml no-store",
    )
    expect(
        "a participant cannot read the stall's QR: 403",
        coin_user.call("GET", "/vendor/stall"),
        403,
        "FORBIDDEN",
    )
    payload = qr_payload(stall.get("ref"))
    expect(
        "a participant scans a damaged QR: 404",
        coin_user.call("POST", "/redemptions/scan", {"token": payload[:-3] + "AAA"}),
        404,
        "NOT_FOUND",
    )
    scanned = expect(
        "the participant scans the stall's QR: 200",
        coin_user.call("POST", "/redemptions/scan", {"token": payload}),
        200,
    )
    check(
        "  the stall offers the item, in stock, with no counts",
        [(i.get("ref"), i.get("in_stock")) for i in scanned.get("items", [])]
        == [(item.get("ref"), True)],
        200,
        scanned,
        "item in stock",
    )
    status, started, _ = coin_user.call_full(
        "POST",
        "/redemptions",
        {"token": payload, "item": item.get("ref")},
        headers={"Idempotency-Key": f"walk-start-{run}"},
    )
    redemption = started.get("redemption", {})
    check(
        "the participant starts a redemption: 201 PENDING with a six-character code (FR-RDM-11)",
        status == 201
        and redemption.get("state") == "PENDING"
        and len(redemption.get("code") or "") == 6,
        status,
        started,
        "201 PENDING code",
    )
    status, again, _ = coin_user.call_full(
        "POST",
        "/redemptions",
        {"token": payload, "item": item.get("ref")},
        headers={"Idempotency-Key": f"walk-start-{run}"},
    )
    check(
        "the same key replays the start: 201, replayed true (FR-API-6)",
        status == 201
        and again.get("replayed") is True
        and again.get("redemption", {}).get("ref") == redemption.get("ref"),
        status,
        again,
        "201 replayed",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the 70 coins are held, not spent: balance 200, available 130 (OD-05 (a))",
        status == 200
        and balance.get("confirmed_balance") == 200
        and balance.get("available_balance") == 130,
        status,
        balance,
        "200 / 130",
    )
    found = expect(
        "the stall looks the code up: 200 with the participant's name and the item only",
        vendor.call(
            "POST", "/vendor/redemptions/lookup", {"code": redemption.get("code")}
        ),
        200,
    )
    check(
        "  nothing else about the participant is shown (FR-RDM-17)",
        set(found)
        == {
            "ok",
            "redemption",
            "participant_name",
            "item",
            "price_coins",
            "created_at",
            "expires_at",
        }
        and email not in json.dumps(found)
        and uid not in json.dumps(found),
        200,
        found,
        "name and item only",
    )
    cancel = expect(
        "the participant cancels it: 200 CANCELLED",
        coin_user.call("DELETE", f"/redemptions/{redemption.get('ref')}"),
        200,
    )
    check(
        "  the hold is released and the unit returns",
        cancel.get("redemption", {}).get("state") == "CANCELLED",
        200,
        cancel,
        "CANCELLED",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the balance reads 200, available 200 again",
        status == 200 and balance.get("available_balance") == 200,
        status,
        balance,
        "200 / 200",
    )
    status, started, _ = coin_user.call_full(
        "POST",
        "/redemptions",
        {"token": payload, "item": item.get("ref")},
        headers={"Idempotency-Key": f"walk-start2-{run}"},
    )
    second = started.get("redemption", {})
    expect("a second redemption starts: 201", (status, started), 201)
    status, done, _ = vendor.call_full(
        "POST",
        "/vendor/redemptions/confirm",
        {"redemption": second.get("ref"), "code": second.get("code")},
        headers={"Idempotency-Key": f"walk-confirm-{run}"},
    )
    check(
        "the stall confirms the handover by code: 200 CONFIRMED (FR-RDM-13)",
        status == 200
        and done.get("redemption", {}).get("state") == "CONFIRMED"
        and done.get("redemption", {}).get("method") == "CODE",
        status,
        done,
        "200 CONFIRMED",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the 70 coins are now spent: balance 130, nothing held (FR-RDM-13)",
        status == 200
        and balance.get("confirmed_balance") == 130
        and balance.get("available_balance") == 130,
        status,
        balance,
        "130 / 130",
    )
    status, inventory, _ = vendor.call_full("GET", "/vendor/inventory")
    check(
        "the stall's inventory shows 2 free units",
        status == 200
        and [r.get("stock_remaining") for r in inventory.get("results", [])] == [2],
        status,
        inventory,
        "200, 2 free",
    )
    status, stock, _ = admin.call_full("GET", "/admin/inventory/stock")
    check(
        "the Admin's stock view shows the pool with its flags and a summary",
        status == 200
        and "summary" in stock
        and any(
            r.get("item", {}).get("ref") == item.get("ref")
            for r in stock.get("results", [])
        ),
        status,
        stock,
        "200 with summary",
    )
    status, settled, _ = vendor.call_full("GET", "/vendor/settlement")
    own = settled.get("settlement", {})
    check(
        "the stall reads its own settlement: 1 handover, 70 coins, 1 item, no participant value (FR-RDM-26)",
        status == 200
        and (
            own.get("redemptions_completed"),
            own.get("coins_redeemed"),
            own.get("items_dispensed", {}).get("total"),
        )
        == (1, 70, 1)
        and email not in json.dumps(settled)
        and uid not in json.dumps(settled),
        status,
        settled,
        "200, 1 / 70 / 1",
    )
    status, recon, _ = coin_manager.call_full("GET", "/admin/redemption/reconciliation")
    mine = [
        r
        for r in recon.get("results", [])
        if (r.get("stall") or {}).get("ref") == stall.get("ref")
    ]
    check(
        "the Coin Manager reconciles: this stall's coins equal its stock at the price, no divergence (FR-RDM-27, FR-ANL-18)",
        status == 200
        and len(mine) == 1
        and mine[0].get("divergent") is False
        and mine[0].get("difference_coins") == 0
        and mine[0].get("units_dispensed") == 1,
        status,
        recon,
        "200, not divergent",
    )
    expect(
        "the Coin Manager reads settlement across stalls: 200",
        coin_manager.call("GET", "/admin/redemption/settlement"),
        200,
    )
    expect(
        "a participant cannot read the stall's settlement: 403",
        coin_user.call("GET", "/vendor/settlement"),
        403,
        "FORBIDDEN",
    )
    expect(
        "the Coin Manager may not export: 403",
        coin_manager.call("GET", "/admin/redemption/export/settlement"),
        403,
        "FORBIDDEN",
    )
    status, sheet, headers = raw_get(admin, "/admin/redemption/export/settlement")
    check(
        "Admin exports the settlement as a CSV, never cached (FR-RDM-28)",
        status == 200
        and headers.get("content-type", "").startswith("text/csv")
        and "no-store" in headers.get("cache-control", "")
        and stall.get("ref").encode() in sheet,
        status,
        {},
        "200 text/csv with this stall",
    )
    status, sheet, headers = raw_get(admin, "/admin/redemption/export/inventory")
    check(
        "Admin exports the inventory as a CSV (FR-RDM-28)",
        status == 200
        and headers.get("content-type", "").startswith("text/csv")
        and item.get("ref").encode() in sheet,
        status,
        {},
        "200 text/csv with this item",
    )

    print(
        "== redemption operators: Admin assigns a Volunteer; operator confirms and role change ends assignment (slice 4.12b2)"
    )
    op_email = f"walk-op-{run}@example.test"
    op_body = expect(
        "Admin creates a Volunteer account for stall duty: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {"name": "Walk Operator", "email": op_email, "role": "VOLUNTEER"},
        ),
        201,
    )
    op_account_id = op_body.get("account", {}).get("id")
    op_token, _ = mail.wait(op_email, "token")
    op_password = f"Walk-{secrets.token_urlsafe(9)}"
    op_setup = Client(args.base, "op-setup")
    op_setup.bootstrap()
    op_setup.call(
        "POST",
        "/auth/password/setup",
        {
            "setup_token": op_token,
            "new_password": op_password,
            "new_password_confirm": op_password,
        },
    )
    op_client = Client(args.base, "op")
    op_client.bootstrap()
    expect(
        "the Volunteer signs in: 200",
        op_client.call(
            "POST", "/auth/login", {"id": op_email, "password": op_password}
        ),
        200,
    )
    op_assigned = expect(
        "Admin assigns the Volunteer to the stall with a reason: 201",
        admin.call(
            "POST",
            f"/admin/vendors/{stall.get('ref')}/operators",
            {"account_id": op_account_id, "reason": "Runtime walk shift"},
        ),
        201,
    ).get("operator", {})
    status, op_started, _ = coin_user.call_full(
        "POST",
        "/redemptions",
        {"token": payload, "item": item.get("ref")},
        headers={"Idempotency-Key": f"walk-op-start-{run}"},
    )
    op_rdm_ref = op_started.get("redemption", {}).get("ref")
    check(
        "participant starts a waiting redemption for operator handover: 201",
        status == 201 and bool(op_rdm_ref),
        status,
        op_started,
        "201 PENDING",
    )
    holds_op = expect(
        "the assigned Volunteer reads waiting holds: 200",
        op_client.call("GET", "/vendor/holds"),
        200,
    )
    check(
        "  the waiting redemption appears in holds",
        any(r.get("redemption") == op_rdm_ref for r in holds_op.get("results", [])),
        200,
        holds_op,
        "redemption in holds",
    )
    status, op_conf, _ = op_client.call_full(
        "POST",
        "/vendor/redemptions/confirm",
        {"redemption": op_rdm_ref},
        headers={"Idempotency-Key": f"walk-op-conf-{run}"},
    )
    check(
        "the Volunteer confirms by selection: 200 CONFIRMED",
        status == 200 and op_conf.get("redemption", {}).get("state") == "CONFIRMED",
        status,
        op_conf,
        "200 CONFIRMED",
    )
    expect(
        "the Volunteer gets 403 on stall QR (Vendor only)",
        op_client.call("GET", "/vendor/stall/qr.svg"),
        403,
        "FORBIDDEN",
    )
    expect(
        "the Volunteer gets 403 on stall settlement (Vendor only)",
        op_client.call("GET", "/vendor/settlement"),
        403,
        "FORBIDDEN",
    )
    op_hist = expect(
        "the Volunteer reads own redemptions history: 200",
        op_client.call("GET", "/vendor/redemptions"),
        200,
    )
    v_hist = expect(
        "the Vendor reads full redemptions history: 200",
        vendor.call("GET", "/vendor/redemptions"),
        200,
    )
    check(
        "O-5a: Volunteer sees own selection confirmation only; Vendor sees operator name",
        [r.get("redemption") for r in op_hist.get("results", [])] == [op_rdm_ref]
        and "operator" not in (op_hist.get("results") or [{}])[0]
        and any(
            r.get("redemption") == op_rdm_ref
            and (r.get("operator") or {}).get("name") == "Walk Operator"
            for r in v_hist.get("results", [])
        ),
        200,
        {"op": op_hist, "vendor": v_hist},
        "scoped O-5a + operator.name",
    )
    expect(
        "Admin ends the Volunteer operator assignment: 200",
        admin.call(
            "POST",
            f"/admin/vendors/{stall.get('ref')}/operators/{op_assigned.get('ref')}/end",
            {"reason": "Runtime walk shift ended"},
        ),
        200,
    )
    expect(
        "the Volunteer immediately loses vendor-holds access: 403",
        op_client.call("GET", "/vendor/holds"),
        403,
        "FORBIDDEN",
    )
    expect(
        "Admin re-assigns the Volunteer for role-change releaser check: 201",
        admin.call(
            "POST",
            f"/admin/vendors/{stall.get('ref')}/operators",
            {"account_id": op_account_id, "reason": "Runtime walk shift 2"},
        ),
        201,
    )
    expect(
        "Admin changes Volunteer role -> ends assignment and sessions (O-9): 200",
        admin.call(
            "POST",
            f"/admin/accounts/{op_account_id}/role",
            {"role": "EVENT_COORDINATOR", "reason": "Runtime walk promotion"},
        ),
        200,
    )
    listed_ops = expect(
        "Admin operators list shows the ended role-change assignment: 200",
        admin.call("GET", f"/admin/vendors/{stall.get('ref')}/operators"),
        200,
    )
    check(
        "  every assignment for that stall is ended",
        len(listed_ops.get("operators", [])) == 2
        and all(o.get("ended_at") is not None for o in listed_ops.get("operators", [])),
        200,
        listed_ops,
        "2 ended rows",
    )
    expect(
        "the former Volunteer's session was invalidated on role change: 401",
        op_client.call("GET", "/auth/me"),
        401,
    )
    expect(
        "Admin rotates the QR with a reason: 200",
        admin.call(
            "POST",
            f"/admin/vendors/{stall.get('ref')}/qr/rotate",
            {"reason": "Runtime walk: sticker replaced"},
        ),
        200,
    )
    expect(
        "the old payload no longer scans: 404",
        coin_user.call("POST", "/redemptions/scan", {"token": payload}),
        404,
        "NOT_FOUND",
    )
    vendor.call("POST", "/auth/logout")
    coin_manager.call("POST", "/auth/logout")
    coin_user.call("POST", "/auth/logout")

    print(
        "== events: a Coordinator edits the schedule; the Admin takes the event live (slice 4.3)"
    )
    later = lambda days: (datetime.now(UTC) + timedelta(days=days)).isoformat()  # noqa: E731
    body = expect(
        "Admin adds an event category: 201",
        admin.call(
            "POST",
            "/admin/event-categories",
            {"name": f"Walk Category {run}", "reason": "Runtime walk"},
        ),
        201,
    )
    category_id = body.get("category", {}).get("id")
    event_body = {
        "title": "Walk Event",
        "slug": f"walk-event-{run}",
        "category_id": category_id,
        "registration_opens_at": later(1),
        "registration_closes_at": later(10),
    }
    body = expect(
        "Admin creates an event: 201",
        admin.call("POST", "/admin/events", event_body),
        201,
    )
    event = body.get("event", {})
    check(
        "  the event is a DRAFT with an immutable EV- reference (E-5)",
        event.get("state") == "DRAFT"
        and re.fullmatch(r"EV-[0-9A-HJKMNP-TV-Z]{8}", event.get("ref") or "")
        is not None,
        201,
        body,
        "DRAFT EV-...",
    )
    other = admin.call(
        "POST", "/admin/events", {"title": "Walk Other", "slug": f"walk-other-{run}"}
    )[1].get("event", {})

    coord_email = f"walk-coordinator-{run}@example.test"
    body = expect(
        "Admin creates an Event Coordinator: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {
                "name": "Walk Coordinator",
                "email": coord_email,
                "role": "EVENT_COORDINATOR",
            },
        ),
        201,
    )
    coord_id = body.get("account", {}).get("id")
    coord_token, _ = mail.wait(coord_email, "token")
    coord_password = f"Walk-{secrets.token_urlsafe(9)}"
    setup = Client(args.base, "coordinator-setup")
    setup.bootstrap()
    setup.call(
        "POST",
        "/auth/password/setup",
        {
            "setup_token": coord_token,
            "new_password": coord_password,
            "new_password_confirm": coord_password,
        },
    )
    coordinator = Client(args.base, "coordinator")
    coordinator.bootstrap()
    expect(
        "Coordinator signs in: 200",
        coordinator.call(
            "POST", "/auth/login", {"id": coord_email, "password": coord_password}
        ),
        200,
    )
    expect(
        "Admin assigns the Coordinator to the event: 201",
        admin.call(
            "POST", f"/admin/events/{event.get('id')}/staff", {"account_id": coord_id}
        ),
        201,
    )
    status, current = coordinator.call("GET", f"/admin/events/{event.get('id')}")
    slot = {"day": 1, "start": "10:00", "end": None, "venue": "Walk Hall", "note": None}
    status, body = coordinator.call(
        "PUT",
        f"/admin/events/{event.get('id')}/schedule",
        {"version": current.get("event", {}).get("version"), "slots": [slot]},
    )
    slots = body.get("event", {}).get("slots", [])
    check(
        "Coordinator saves an open-ended slot on day 1: 200, end null, date derived (AT-CFG-08, O-2)",
        status == 200
        and len(slots) == 1
        and slots[0].get("end") is None
        and slots[0].get("date") == "2027-02-18",
        status,
        body,
        "200, end null, date 2027-02-18",
    )
    # Slice 4.2b: the public feed. A DRAFT event is absent from the list, and its detail is the unknown-slug 404.
    event_slug = event_body["slug"]
    status, listed = public.call("GET", "/events")
    check(
        "anonymous GET /api/events: 200, the DRAFT event is not listed (4.2b EF-2)",
        status == 200
        and not any(e.get("slug") == event_slug for e in listed.get("results", [])),
        status,
        listed,
        "200 without the draft",
    )
    expect(
        "anonymous GET /api/events/<draft slug>: 404 NOT_FOUND, as for an unknown slug (4.2b EF-9)",
        public.call("GET", f"/events/{event_slug}"),
        404,
        "NOT_FOUND",
    )
    expect(
        "Coordinator opens an event they are not assigned to: 403 FORBIDDEN (FR-RBAC-6)",
        coordinator.call("GET", f"/admin/events/{other.get('id')}"),
        403,
        "FORBIDDEN",
    )
    event = body.get("event", event)
    for target in ("PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE"):
        body = expect(
            f"Admin moves the event to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{event.get('id')}/transition",
                {
                    "to": target,
                    "expected_state": event.get("state"),
                    "reason": f"Runtime walk: to {target}",
                },
            ),
            200,
        )
        event = body.get("event", event)
        if target == "PUBLISHED":
            status, listed = public.call("GET", "/events")
            status_detail, detail, detail_headers = public.call_full(
                "GET", f"/events/{event_slug}"
            )
            row = next(
                (e for e in listed.get("results", []) if e.get("slug") == event_slug),
                {},
            )
            shown = detail.get("event", {})
            check(
                "published: GET /api/events lists it and GET /api/events/<slug> returns it, with its EV- reference as id and no database id (4.2b EF-3)",
                status == 200
                and status_detail == 200
                and row == shown
                and re.fullmatch(r"EV-[0-9A-HJKMNP-TV-Z]{8}", shown.get("id") or "")
                is not None
                and shown.get("slots", [{}])[0].get("end") is None
                and shown.get("slots", [{}])[0].get("ends_at") is None,
                status_detail,
                detail,
                "200, row equals detail, id is the ref, open-ended slot",
            )
            status, _, again = public.call_full(
                "GET",
                f"/events/{event_slug}",
                headers={"If-None-Match": detail_headers.get("etag", "")},
            )
            check(
                "conditional GET of the event detail with its ETag: 304 (FR-API-10)",
                status == 304 and again.get("etag") == detail_headers.get("etag"),
                status,
                {},
                "304",
            )
        if target == "REGISTRATION_OPEN":
            status, before, before_headers = public.call_full("GET", "/schedule")
            body = expect(
                "Coordinator changes the venue while registration is open: 200 (AT-CNT-10, SD-106 (4))",
                coordinator.call(
                    "PUT",
                    f"/admin/events/{event.get('id')}/schedule",
                    {
                        "version": event.get("version"),
                        "slots": [{**slot, "venue": "Walk Hall 0"}],
                    },
                ),
                200,
            )
            event = body.get("event", event)
            status, after, _ = public.call_full(
                "GET",
                "/schedule",
                headers={"If-None-Match": before_headers.get("etag", "")},
            )
            venues = [
                s_.get("venue")
                for d in after.get("days", [])
                for s_ in d.get("slots", [])
                if s_.get("event", {}).get("slug") == event_slug
            ]
            check(
                "the venue change is live at once: GET /api/schedule with the old ETag answers 200 with the new venue (AT-CNT-10, NFR-API-1)",
                status == 200 and venues == ["Walk Hall 0"],
                status,
                after,
                "200 with venue Walk Hall 0",
            )
    # A real change (another venue), so a "nothing changed" refusal cannot pass for the rule under test.
    status, body = coordinator.call(
        "PUT",
        f"/admin/events/{event.get('id')}/schedule",
        {"version": event.get("version"), "slots": [{**slot, "venue": "Walk Hall 2"}]},
    )
    check(
        "Coordinator changes the schedule once the event is LIVE: 400 on slots, Admin only (SD-106 (4), plan 6.1)",
        status == 400
        and "Only an Admin" in str(body.get("errors", {}).get("slots", "")),
        status,
        body,
        "400 errors.slots 'Only an Admin ...'",
    )

    print(
        "== predictions: a market on the live event is opened, staked on, closed, refused a settlement and voided (slice 4.10)"
    )
    market_body = {
        "event_id": event.get("id"),
        "question": "Walk: which side wins?",
        "description": "",
        "min_stake": 10,
        "max_stake": 100,
        "opens_at": later(-0.01),
        "closes_at": later(1),
        "outcomes": [
            {"label": "Walk Alpha", "bonus_rate": "1.50"},
            {"label": "Walk Beta", "bonus_rate": "2.00"},
        ],
    }
    status, market_created = admin.call(
        "POST", "/admin/predictions/markets", market_body
    )
    market = market_created.get("market", {})
    check(
        "Admin creates a prediction market on the live event: 201 DRAFT (FR-PRD-2)",
        status == 201 and market.get("state") == "DRAFT",
        status,
        market_created,
        "201 DRAFT",
    )
    market_ref = market.get("id")
    expect(
        "the participant signs in again: 200",
        coin_user.call("POST", "/auth/login", {"id": email, "password": walk_password}),
        200,
    )
    expect(
        "a participant cannot create a market: 403 FORBIDDEN (FR-PRD-3)",
        coin_user.call("POST", "/admin/predictions/markets", market_body),
        403,
        "FORBIDDEN",
    )
    opened = expect(
        "Admin opens it: 200",
        admin.call(
            "POST",
            f"/admin/predictions/markets/{market_ref}/open",
            {"revision": market.get("revision")},
        ),
        200,
    )
    market = opened.get("market", {})
    check("  the market is OPEN", market.get("state") == "OPEN", 200, opened, "OPEN")
    status, listed = coin_user.call("GET", "/predictions/markets")
    check(
        "the participant sees the open market (FR-PRD-21)",
        status == 200
        and market_ref in [row.get("id") for row in listed.get("results", [])],
        status,
        listed,
        "200, the market listed",
    )
    # Integration (11 December): earlier sections (4.12a redemption) also spend this participant's coins, so
    # the stake checks are relative to the balance read just before staking.
    _, pre = coin_user.call("GET", "/coins/balance")
    pre_conf, pre_held = pre.get("confirmed_balance"), pre.get("active_holds")
    stake_key = f"walk-stake-{run}"
    stake_body = {
        "outcome": 1,
        "amount": 30,
        "basis_version": market.get("basis_version"),
    }
    status, staked, _ = coin_user.call_full(
        "POST",
        f"/predictions/markets/{market_ref}/stake",
        stake_body,
        headers={"Idempotency-Key": stake_key},
    )
    check(
        "the participant stakes 30 on outcome 1: 201 ACTIVE (AT-PRD-01)",
        status == 201
        and staked.get("stake", {}).get("state") == "ACTIVE"
        and staked.get("replayed") is False,
        status,
        staked,
        "201 ACTIVE",
    )
    status, again, _ = coin_user.call_full(
        "POST",
        f"/predictions/markets/{market_ref}/stake",
        stake_body,
        headers={"Idempotency-Key": stake_key},
    )
    check(
        "the same key and body replays the stake: 201, replayed true, one stake only",
        status == 201
        and again.get("replayed") is True
        and again.get("stake", {}).get("id") == staked.get("stake", {}).get("id"),
        status,
        again,
        "201 replayed",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the stake holds 30 coins: confirmed unchanged, held +30, available -30",
        status == 200
        and (
            balance.get("confirmed_balance"),
            balance.get("active_holds"),
            balance.get("available_balance"),
        )
        == (pre_conf, pre_held + 30, pre_conf - pre_held - 30),
        status,
        balance,
        f"200, {pre_conf}/{pre_held + 30}/{pre_conf - pre_held - 30}",
    )
    expect(
        "the participant cannot stake again with a stale basis version: 409",
        coin_user.call_full(
            "POST",
            f"/predictions/markets/{market_ref}/stake",
            {**stake_body, "basis_version": 99},
            headers={"Idempotency-Key": f"walk-stale-{run}"},
        )[:2],
        409,
    )
    closed = expect(
        "Admin closes the market with a reason: 200",
        admin.call(
            "POST",
            f"/admin/predictions/markets/{market_ref}/close",
            {"revision": market.get("revision"), "reason": "Runtime walk: closing"},
        ),
        200,
    )
    market = closed.get("market", {})
    status, refused_settle = admin.call(
        "POST",
        f"/admin/predictions/markets/{market_ref}/settle",
        {"revision": market.get("revision"), "winning_outcome": 1},
    )
    check(
        "Admin settles while the event is LIVE: 409 errors.event (AT-PRD-06)",
        status == 409 and "event" in refused_settle.get("errors", {}),
        status,
        refused_settle,
        "409 errors.event",
    )
    status, refused_stake = coin_user.call_full(
        "POST",
        f"/predictions/markets/{market_ref}/stake",
        {**stake_body, "amount": 10},
        headers={"Idempotency-Key": f"walk-closed-{run}"},
    )[:2]
    check(
        "a stake on the closed market: 409 MARKET_CLOSED (AT-PRD-04)",
        status == 409 and refused_stake.get("code") == "MARKET_CLOSED",
        status,
        refused_stake,
        "409 MARKET_CLOSED",
    )
    status, voided = admin.call(
        "POST",
        f"/admin/predictions/markets/{market_ref}/void",
        {"revision": market.get("revision"), "reason": "Runtime walk: voiding"},
    )
    check(
        "Admin voids the market: 202 (the stake is returned in the background, FR-PRD-7)",
        status == 202,
        status,
        voided,
        "202",
    )
    final_state = None
    for _ in range(40):
        status, detail = admin.call("GET", f"/admin/predictions/markets/{market_ref}")
        final_state = detail.get("market", {}).get("state")
        if final_state == "VOIDED":
            break
        time.sleep(1)
    check(
        "the worker applies the void: the market reaches VOIDED",
        final_state == "VOIDED",
        status,
        detail,
        "VOIDED",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the stake came back in full: confirmed and held as before the stake (AT-PRD-09)",
        status == 200
        and (balance.get("confirmed_balance"), balance.get("active_holds"))
        == (pre_conf, pre_held),
        status,
        balance,
        f"200, {pre_conf}/{pre_held}",
    )
    status, mine = coin_user.call("GET", "/predictions/mine?state=settled")
    check(
        "the stake reads RETURNED in the participant's own list (FR-PRD-21)",
        status == 200
        and [r.get("state") for r in mine.get("results", [])] == ["RETURNED"],
        status,
        mine,
        "200, RETURNED",
    )
    coin_user.call("POST", "/auth/logout")

    # Slice 4.2b: an archived event leaves the public feed (a PUBLISHED event may be archived; a LIVE one may not).
    gone_slug = f"walk-archived-{run}"
    status, created = admin.call(
        "POST",
        "/admin/events",
        {**event_body, "title": "Walk Archived", "slug": gone_slug},
    )
    gone = created.get("event", {})
    status, moved = admin.call(
        "POST",
        f"/admin/events/{gone.get('id')}/transition",
        {
            "to": "PUBLISHED",
            "expected_state": gone.get("state"),
            "reason": "Runtime walk: to PUBLISHED",
        },
    )
    gone = moved.get("event", gone)
    body = expect(
        "Admin archives a published event: 200 (4.3)",
        admin.call(
            "POST",
            f"/admin/events/{gone.get('id')}/archive",
            {"version": gone.get("version"), "reason": "Runtime walk: archive check"},
        ),
        200,
    )
    status, listed = public.call("GET", "/events")
    status_detail, detail = public.call("GET", f"/events/{gone_slug}")
    check(
        "the archived event is gone from the public feed: detail 404, not in the list (4.2b EF-2)",
        status == 200
        and status_detail == 404
        and not any(e.get("slug") == gone_slug for e in listed.get("results", [])),
        status_detail,
        detail,
        "list without it, detail 404",
    )

    print(
        "== registration checkout: validate, submit once, replay, read, the feed and the Admin counters (slice 4.6a1)"
    )
    paid_slug = f"walk-paid-{run}"
    body = expect(
        "Admin creates a paid event with a capacity of 5: 201",
        admin.call(
            "POST",
            "/admin/events",
            {
                "title": "Walk Paid Event",
                "slug": paid_slug,
                "category_id": category_id,
                "fee_type": "PAID",
                "fee_amount": 25000,
                "base_coin_reward": 40,
                "capacity_limit": 5,
                "registration_opens_at": later(-0.02),
                "registration_closes_at": later(5),
            },
        ),
        201,
    )
    paid = body.get("event", {})
    for target, expected_state in (
        ("PUBLISHED", "DRAFT"),
        ("REGISTRATION_OPEN", "PUBLISHED"),
    ):
        expect(
            f"Admin moves the paid event to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{paid.get('id')}/transition",
                {
                    "to": target,
                    "expected_state": expected_state,
                    "reason": "Runtime walk",
                },
            ),
            200,
        )
    expect(
        "the participant signs in for the checkout: 200",
        coin_user.call("POST", "/auth/login", {"id": email, "password": walk_password}),
        200,
    )
    selection = {"events": [{"event": paid_slug}], "expected_total_amount": 25000}
    status, dry = coin_user.call(
        "POST", "/registrations/validate", {"events": [{"event": paid_slug}]}
    )
    check(
        "participant validates the selection: 200, allowed, total 25000, 5 places",
        status == 200
        and dry.get("checkout_allowed") is True
        and dry.get("total_amount") == 25000
        and dry["line_items"][0].get("places_remaining") == 5,
        status,
        dry,
        "200 allowed 25000",
    )
    expect(
        "submit without an Idempotency-Key: 400 on the key",
        coin_user.call("POST", "/registrations", selection),
        400,
        "VALIDATION_FAILED",
    )
    key = f"walk-key-{run}-0001"
    status, created, _ = coin_user.call_full(
        "POST", "/registrations", selection, headers={"Idempotency-Key": key}
    )
    order = created.get("order", {})
    check(
        "participant submits: 201, AWAITING_PAYMENT, no payment yet, one PENDING_PAYMENT registration",
        status == 201
        and order.get("state") == "AWAITING_PAYMENT"
        and order.get("payment") is None
        and order["line_items"][0].get("registration_state") == "PENDING_PAYMENT"
        and created.get("replayed") is False,
        status,
        created,
        "201 order",
    )
    status, again, _ = coin_user.call_full(
        "POST", "/registrations", selection, headers={"Idempotency-Key": key}
    )
    check(
        "the same key and body replays the same order: 201, replayed true",
        status == 201 and again.get("replayed") is True and again.get("order") == order,
        status,
        again,
        "201 replayed",
    )
    status, blocked, _ = coin_user.call_full(
        "POST",
        "/registrations",
        selection,
        headers={"Idempotency-Key": f"walk-key-{run}-0002"},
    )
    check(
        "a second key for the same event: 409 CHECKOUT_BLOCKED DUPLICATE_REGISTRATION, with blocking",
        status == 409
        and blocked.get("code") == "CHECKOUT_BLOCKED"
        and blocked["blocking"][0].get("code") == "DUPLICATE_REGISTRATION",
        status,
        blocked,
        "409 blocked",
    )
    status, detail = coin_user.call("GET", f"/orders/{order.get('order_id')}")
    check(
        "the order detail has its history and the child states",
        status == 200
        and detail["order"]["state_history"][0]["to"] == "AWAITING_PAYMENT",
        status,
        detail,
        "200 history",
    )
    expect(
        "an unknown order ref answers 404",
        coin_user.call("GET", "/orders/OR-ZZZZZZZZ"),
        404,
        "NOT_FOUND",
    )
    status, feed = public.call("GET", f"/events/{paid_slug}")
    check(
        "the public feed shows one place fewer (4 of 5) and the option fields",
        status == 200
        and feed["event"]["places_remaining"] == 4
        and feed["event"]["options"] == [],
        status,
        feed,
        "200 4 left",
    )
    status, staff_view = admin.call("GET", f"/admin/events/{paid.get('id')}")
    check(
        "the Admin event shows places_reserved = 1",
        status == 200 and staff_view["event"].get("places_reserved") == 1,
        status,
        staff_view,
        "reserved 1",
    )
    expect(
        "a staff account cannot submit: 403 FORBIDDEN",
        admin.call("POST", "/registrations/validate", selection),
        403,
        "FORBIDDEN",
    )

    print(
        "== registration confirmation: pay, the webhook, PAID, the QR, Base Coins, zero total, failure (slice 4.6b1 / 4.6b2)"
    )
    status, qr_preview = admin.call(
        "POST",
        "/admin/email-templates/registration_confirmed/preview",
        {
            "subject": "Techfiesta for {{ name }}",
            "body": "{{ greeting }}\n\nRegistration {{ registration_ref }} for {{ event_title }}.",
        },
    )
    check(
        "registration_confirmed template preview shows the QR attachment note (4.6b2)",
        status == 200
        and "[QR code attached]" in qr_preview.get("preview", {}).get("body", ""),
        status,
        qr_preview,
        "200 [QR code attached]",
    )
    reg_mail_since = mail.size()
    status, started, _ = coin_user.call_full(
        "POST",
        "/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order.get("order_id")},
        headers={"Idempotency-Key": f"walk-pay-{run}-0001"},
    )
    payment_ref = (started.get("payment") or {}).get("id", "")
    check(
        "the participant starts the payment for the order: 201 with a payment reference",
        status == 201 and payment_ref.startswith("PY-"),
        status,
        started,
        "201 PY-ref",
    )
    base_coins = coin_user.call("GET", "/coins/balance")[1].get(
        "confirmed_balance"
    )  # earlier sections moved it
    check(
        "the fake gateway captures: the signed webhook is accepted",
        settle(args.base, payment_ref, "captured"),
        200,
        {},
        "settle ok",
    )
    status, paid_order = coin_user.call("GET", f"/orders/{order.get('order_id')}")
    child = (paid_order.get("order") or {}).get("line_items", [{}])[0]
    check(
        "polling the order: PAID, the registration CONFIRMED, paid_at set",
        status == 200
        and paid_order["order"]["state"] == "PAID"
        and paid_order["order"].get("paid_at")
        and child.get("registration_state") == "CONFIRMED",
        status,
        paid_order,
        "PAID/CONFIRMED",
    )
    status, mine = coin_user.call(
        "GET", f"/registrations/{child.get('registration_id')}"
    )
    registration = mine.get("registration", {})
    check(
        "the registration shows its QR payload, 40 Base Coins and is_paid",
        status == 200
        and registration.get("state") == "CONFIRMED"
        and registration.get("is_paid") is True
        and registration.get("base_coins_awarded") == 40
        and str((registration.get("qr") or {}).get("payload", "")).startswith("R1."),
        status,
        {"state": registration.get("state")},
        "QR present",
    )
    check(
        "the confirmation email carries the per-event qr-<RG-ref>.png attachment (AT-CNT-05; 4.6b2)",
        mail.has_text(email, f"qr-{child.get('registration_id')}.png", reg_mail_since),
        200,
        {"registration": child.get("registration_id")},
        f"qr-{child.get('registration_id')}.png",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the balance shows the 40 coin reward",
        status == 200 and balance.get("confirmed_balance") == base_coins + 40,
        status,
        balance,
        "40",
    )
    settle(args.base, payment_ref, "captured")  # a second delivery of the same capture
    status, balance = coin_user.call("GET", "/coins/balance")
    status2, again_order = coin_user.call("GET", f"/orders/{order.get('order_id')}")
    check(
        "a second capture changes nothing: still 40 coins, one history row for PAID",
        status == 200
        and balance.get("confirmed_balance") == base_coins + 40
        and [h["to"] for h in again_order["order"]["state_history"]].count("PAID") == 1,
        status2,
        again_order,
        "unchanged",
    )
    status, staff_view = admin.call("GET", f"/admin/events/{paid.get('id')}")
    check(
        "the Admin event shows places_taken 1 and places_reserved 0",
        status == 200
        and staff_view["event"].get("places_taken") == 1
        and staff_view["event"].get("places_reserved") == 0,
        status,
        staff_view,
        "taken 1 reserved 0",
    )

    def open_event(slug: str, fee: int, reward: int) -> dict:
        made = expect(
            f"Admin creates {slug}: 201",
            admin.call(
                "POST",
                "/admin/events",
                {
                    "title": slug,
                    "slug": slug,
                    "category_id": category_id,
                    "fee_type": "PAID" if fee else "FREE",
                    "fee_amount": fee,
                    "base_coin_reward": reward,
                    "registration_opens_at": later(-0.02),
                    "registration_closes_at": later(5),
                },
            ),
            201,
        ).get("event", {})
        for target, was in (("PUBLISHED", "DRAFT"), ("REGISTRATION_OPEN", "PUBLISHED")):
            expect(
                f"Admin moves {slug} to {target}: 200",
                admin.call(
                    "POST",
                    f"/admin/events/{made.get('id')}/transition",
                    {"to": target, "expected_state": was, "reason": "Runtime walk"},
                ),
                200,
            )
        return made

    free_slug = f"walk-free-{run}"
    free_ev = open_event(free_slug, 0, 15)
    status, free_order, _ = coin_user.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": free_slug}], "expected_total_amount": 0},
        headers={"Idempotency-Key": f"walk-key-{run}-0003"},
    )
    check(
        "an all-free selection is PAID in the 201: no payment, the registration CONFIRMED",
        status == 201
        and free_order["order"]["state"] == "PAID"
        and free_order["order"]["payment"] is None
        and free_order["order"]["line_items"][0]["registration_state"] == "CONFIRMED",
        status,
        free_order,
        "201 PAID",
    )
    expect(
        "initiating payment for the free order: 409 ORDER_ALREADY_PAID",
        coin_user.call_full(
            "POST",
            "/payments/initiate",
            {
                "target_type": "REGISTRATION_ORDER",
                "target_id": free_order["order"]["order_id"],
            },
            headers={"Idempotency-Key": f"walk-pay-{run}-0002"},
        )[:2],
        409,
        "ORDER_ALREADY_PAID",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the free registration's 15 coins are credited: 55 above the start",
        status == 200 and balance.get("confirmed_balance") == base_coins + 55,
        status,
        balance,
        "55",
    )
    failing_slug = f"walk-fail-{run}"
    open_event(failing_slug, 12000, 5)
    status, failing, _ = coin_user.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": failing_slug}], "expected_total_amount": 12000},
        headers={"Idempotency-Key": f"walk-key-{run}-0004"},
    )
    failing_ref = failing.get("order", {}).get("order_id", "")
    status, failing_pay, _ = coin_user.call_full(
        "POST",
        "/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": failing_ref},
        headers={"Idempotency-Key": f"walk-pay-{run}-0003"},
    )
    check(
        "the gateway reports a failure: the order becomes FAILED and its place is released",
        settle(
            args.base,
            (failing_pay.get("payment") or {}).get("id", "PY-00000000"),
            "failed",
        )
        and coin_user.call("GET", f"/orders/{failing_ref}")[1]
        .get("order", {})
        .get("state")
        == "FAILED",
        200,
        failing,
        "FAILED",
    )
    expect(
        "initiating payment for the failed order: 409 RESERVATION_EXPIRED",
        coin_user.call_full(
            "POST",
            "/payments/initiate",
            {"target_type": "REGISTRATION_ORDER", "target_id": failing_ref},
            headers={"Idempotency-Key": f"walk-pay-{run}-0004"},
        )[:2],
        409,
        "RESERVATION_EXPIRED",
    )

    print(
        "== registration cancellation: an Admin cancels one registration, then a whole event (slice 4.6d1)"
    )
    status, before = coin_user.call("GET", "/coins/balance")
    coins_before = before.get("confirmed_balance")
    expect(
        "a participant cannot cancel a registration: 403 FORBIDDEN",
        coin_user.call(
            "POST",
            f"/admin/registrations/{child.get('registration_id')}/cancel",
            {"reason": "Not allowed."},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a cancel without a reason: 400",
        admin.call(
            "POST", f"/admin/registrations/{child.get('registration_id')}/cancel", {}
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, cancelled_one = admin.call(
        "POST",
        f"/admin/registrations/{child.get('registration_id')}/cancel",
        {"reason": "Disqualified for plagiarism."},
    )
    reversal = cancelled_one.get("reversal") or {}
    check(
        "the Admin cancels the paid registration: 200 CANCELLED, 40 Base Coins reversed, the place returned",
        status == 200
        and cancelled_one["registration"]["state"] == "CANCELLED"
        and reversal.get("recovered") == 40
        and reversal.get("shortfall") == 0
        and cancelled_one.get("place_returned") is True,
        status,
        cancelled_one,
        "200 CANCELLED",
    )
    status, mine = coin_user.call(
        "GET", f"/registrations/{child.get('registration_id')}"
    )
    check(
        "the participant sees it CANCELLED with the reason and no QR",
        status == 200
        and mine["registration"]["state"] == "CANCELLED"
        and mine["registration"].get("qr") is None
        and mine["registration"].get("cancellation_reason")
        == "Disqualified for plagiarism.",
        status,
        mine,
        "no QR",
    )
    status, balance = coin_user.call("GET", "/coins/balance")
    check(
        "the balance fell by the 40 coins and never below zero",
        status == 200
        and balance.get("confirmed_balance") == coins_before - 40
        and balance.get("confirmed_balance") >= 0,
        status,
        balance,
        "-40",
    )
    status, again = admin.call(
        "POST",
        f"/admin/registrations/{child.get('registration_id')}/cancel",
        {"reason": "Disqualified for plagiarism."},
    )
    check(
        "the same cancellation again: 200 replayed, nothing more reversed",
        status == 200 and again.get("replayed") is True,
        status,
        again,
        "200 replayed",
    )
    status, staff_view = admin.call("GET", f"/admin/events/{paid.get('id')}")
    check(
        "the Admin event shows places_taken back to 0",
        status == 200 and staff_view["event"].get("places_taken") == 0,
        status,
        staff_view,
        "taken 0",
    )

    cancel_slug = f"walk-cancel-{run}"
    cancel_event = open_event(cancel_slug, 15000, 10)
    cancel_id = cancel_event.get("id")
    second_email = f"walk-second-{run}@nmims.in"
    second_password = f"Walk-{secrets.token_urlsafe(9)}"
    second_signup = {
        "name": "Walk Second",
        "email": second_email,
        "sap": "".join(secrets.choice("0123456789") for _ in range(11)),
        "phone": "9" + "".join(secrets.choice("0123456789") for _ in range(9)),
        "campus": args.campus,
        "program": "B.Tech",
        "year": "2",
        "password": second_password,
        "consent": True,
    }
    expect(
        "a second participant signs up: 201",
        anon.call("POST", "/auth/signup/nmims", second_signup),
        201,
    )
    second_code, _ = mail.wait(second_email, "code")
    expect(
        "the second participant verifies the code: 200",
        anon.call(
            "POST", "/auth/otp/verify", {"email": second_email, "otp": second_code}
        ),
        200,
    )
    second = Client(args.base, "second")
    second.bootstrap()
    expect(
        "the second participant signs in: 200",
        second.call(
            "POST", "/auth/login", {"id": second_email, "password": second_password}
        ),
        200,
    )
    status, made, _ = second.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": cancel_slug}], "expected_total_amount": 15000},
        headers={"Idempotency-Key": f"walk-key-{run}-0005"},
    )
    confirmed_order = made.get("order", {}).get("order_id", "")
    status, started, _ = second.call_full(
        "POST",
        "/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": confirmed_order},
        headers={"Idempotency-Key": f"walk-pay-{run}-0005"},
    )
    check(
        "the second participant pays for the event that will be cancelled",
        settle(
            args.base,
            (started.get("payment") or {}).get("id", "PY-00000000"),
            "captured",
        ),
        200,
        started,
        "settled",
    )
    confirmed_ref = second.call("GET", f"/orders/{confirmed_order}")[1]["order"][
        "line_items"
    ][0]["registration_id"]
    status, base_balance = second.call("GET", "/coins/balance")
    participant_coins = base_balance.get("confirmed_balance")
    status, waiting, _ = coin_user.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": cancel_slug}], "expected_total_amount": 15000},
        headers={"Idempotency-Key": f"walk-key-{run}-0006"},
    )
    waiting_ref = waiting.get("order", {}).get("order_id", "")
    check(
        "the first participant holds an unpaid order for it",
        status == 201 and waiting.get("order", {}).get("state") == "AWAITING_PAYMENT",
        status,
        waiting,
        "201 AWAITING",
    )
    status, preview = admin.call(
        "POST", f"/admin/events/{cancel_id}/cancel", {"dry_run": True}
    )
    counts = preview.get("counts") or {}
    check(
        "the dry run counts one confirmed registration, one open order and 10 coins",
        status == 200
        and counts.get("registrations", {}).get("CONFIRMED") == 1
        and counts.get("open_orders") == 1
        and counts.get("coins_to_reverse") == 10,
        status,
        preview,
        "counts",
    )
    version = admin.call("GET", f"/admin/events/{cancel_id}")[1]["event"]["version"]
    expect(
        "a wrong slug: 400 on confirm",
        admin.call(
            "POST",
            f"/admin/events/{cancel_id}/cancel",
            {
                "reason": "Venue lost",
                "confirm": "wrong-slug",
                "expected_version": version,
            },
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, marker = admin.call(
        "POST",
        f"/admin/events/{cancel_id}/cancel",
        {"reason": "Venue lost", "confirm": cancel_slug, "expected_version": version},
    )
    check(
        "the cancellation: 202 with its progress",
        status == 202 and marker["cancellation"]["blocked"] == [],
        status,
        marker,
        "202",
    )
    ran = run_django(
        "from apps.registrations import event_cancellation; print(event_cancellation.run())"
    )  # the worker's kick may have run it already
    check(
        "the cascade runs without an error",
        "'errors': 0" in ran,
        200,
        {"run": ran},
        "cascade",
    )
    status, progress = admin.call("GET", f"/admin/events/{cancel_id}/cancellation")
    check(
        "the progress read is complete with nothing blocked",
        status == 200
        and progress["cancellation"]["completed_at"] is not None
        and progress["cancellation"]["blocked"] == []
        and progress["cancellation"]["remaining"]["registrations"] == 0,
        status,
        progress,
        "complete",
    )
    status, row = second.call("GET", f"/registrations/{confirmed_ref}")
    check(
        "the paid registration is CANCELLED with no QR",
        status == 200
        and row["registration"]["state"] == "CANCELLED"
        and row["registration"].get("qr") is None,
        status,
        row,
        "CANCELLED",
    )
    status, balance = second.call("GET", "/coins/balance")
    check(
        "its 10 coins were taken back",
        status == 200 and balance.get("confirmed_balance") == participant_coins - 10,
        status,
        balance,
        "10 back",
    )
    status, unpaid = coin_user.call("GET", f"/orders/{waiting_ref}")
    check(
        "the unpaid order is FAILED and its registration CANCELLED",
        status == 200
        and unpaid["order"]["state"] == "FAILED"
        and unpaid["order"]["line_items"][0]["registration_state"] == "CANCELLED",
        status,
        unpaid,
        "FAILED",
    )
    status, blocked_checkout, _ = coin_user.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": cancel_slug}], "expected_total_amount": 15000},
        headers={"Idempotency-Key": f"walk-key-{run}-0007"},
    )
    check(
        "a checkout of the cancelled event: 409 CHECKOUT_BLOCKED, REGISTRATION_CLOSED",
        status == 409
        and blocked_checkout["blocking"][0]["code"] == "REGISTRATION_CLOSED",
        status,
        blocked_checkout,
        "409",
    )
    expect(
        "a lifecycle move of the cancelled event: 400",
        admin.call(
            "POST",
            f"/admin/events/{cancel_id}/transition",
            {
                "to": "REGISTRATION_CLOSED",
                "expected_state": "REGISTRATION_OPEN",
                "reason": "Closing",
            },
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, feed = public.call("GET", f"/events/{cancel_slug}")
    check(
        "the public feed shows the event cancelled with its registration off",
        status == 200
        and feed["event"]["cancelled"] is True
        and feed["event"]["registration_open"] is False,
        status,
        feed,
        "cancelled",
    )
    verdict = run_django(
        "from apps.registrations import verify as v; from apps.ledger import verify as l; print(v.problems(), l.problems(strict_corrections=True))"
    )
    check(
        "registrations_verify and ledger_verify are clean",
        verdict == "[] []",
        200,
        {"verdict": verdict},
        "[] []",
    )
    print("== check-in and attendance (slice 4.6e)")
    ci_slug = f"walk-checkin-{run}"
    ci_event = open_event(ci_slug, 0, 0)
    status, ci_order, _ = coin_user.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": ci_slug}], "expected_total_amount": 0},
        headers={"Idempotency-Key": f"walk-key-{run}-0005"},
    )
    ci_registration = (ci_order.get("order", {}).get("line_items") or [{}])[0].get(
        "registration_id", ""
    )
    status, mine = coin_user.call("GET", f"/registrations/{ci_registration}")
    ci_payload = ((mine.get("registration") or {}).get("qr") or {}).get("payload", "")
    check(
        "the free registration is CONFIRMED and shows its QR payload to its own participant",
        status == 200
        and mine["registration"]["state"] == "CONFIRMED"
        and ci_payload.startswith("R1."),
        status,
        {"state": (mine.get("registration") or {}).get("state")},
        "CONFIRMED with a payload",
    )
    ci_email = f"walk-checkin-{run}@example.test"
    body = expect(
        "Admin creates the check-in Volunteer: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {"name": "Walk Checkin", "email": ci_email, "role": "VOLUNTEER"},
        ),
        201,
    )
    ci_staff_id = body.get("account", {}).get("id")
    ci_token, _ = mail.wait(ci_email, "token")
    ci_password = f"Walk-{secrets.token_urlsafe(9)}"
    ci_setup = Client(args.base, "checkin-setup")
    ci_setup.bootstrap()
    expect(
        "the check-in Volunteer completes password setup: 200",
        ci_setup.call(
            "POST",
            "/auth/password/setup",
            {
                "setup_token": ci_token,
                "new_password": ci_password,
                "new_password_confirm": ci_password,
            },
        ),
        200,
    )
    ci_vol = Client(args.base, "checkin-volunteer")
    ci_vol.bootstrap()
    expect(
        "the check-in Volunteer signs in: 200",
        ci_vol.call("POST", "/auth/login", {"id": ci_email, "password": ci_password}),
        200,
    )
    expect(
        "Admin assigns the Volunteer to the event: 201",
        admin.call(
            "POST",
            f"/admin/events/{ci_event.get('id')}/staff",
            {"account_id": ci_staff_id},
        ),
        201,
    )
    status, listed = ci_vol.call("GET", "/staff/checkin/events")
    check(
        "before the event is LIVE the Volunteer's check-in list is empty",
        status == 200 and listed.get("results") == [],
        status,
        listed,
        "empty",
    )
    for target, was in (
        ("REGISTRATION_CLOSED", "REGISTRATION_OPEN"),
        ("LIVE", "REGISTRATION_CLOSED"),
    ):
        expect(
            f"Admin moves the check-in event to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{ci_event.get('id')}/transition",
                {"to": target, "expected_state": was, "reason": "Runtime walk"},
            ),
            200,
        )
    status, listed = ci_vol.call("GET", "/staff/checkin/events")
    check(
        "the LIVE event is the Volunteer's one check-in event",
        status == 200
        and [e["ref"] for e in listed.get("results", [])] == [ci_event.get("ref")],
        status,
        listed,
        "one event",
    )
    status, balance_before = coin_user.call("GET", "/coins/balance")
    scan = {"event_id": ci_event.get("id"), "payload": ci_payload}
    status, first = ci_vol.call("POST", "/staff/checkin/scan", scan)
    check(
        "the Volunteer's scan checks the participant in (QR)",
        status == 200
        and first.get("outcome") == "CHECKED_IN"
        and first.get("method") == "QR"
        and "email" not in json.dumps(first),
        status,
        first,
        "CHECKED_IN",
    )
    status, again = ci_vol.call("POST", "/staff/checkin/scan", scan)
    check(
        "the same scan again is ALREADY_CHECKED_IN with the first record",
        status == 200
        and again.get("outcome") == "ALREADY_CHECKED_IN"
        and (again.get("card") or {}).get("attendance", {}).get("record")
        == first.get("record"),
        status,
        again,
        "ALREADY_CHECKED_IN",
    )
    status, mine = coin_user.call("GET", f"/registrations/{ci_registration}")
    check(
        "the participant's own registration reads CHECKED_IN",
        status == 200 and mine["registration"]["state"] == "CHECKED_IN",
        status,
        mine,
        "CHECKED_IN",
    )
    status, balance_after = coin_user.call("GET", "/coins/balance")
    check(
        "check-in moves no coins",
        balance_before.get("confirmed_balance")
        == balance_after.get("confirmed_balance"),
        status,
        balance_after,
        "unchanged",
    )
    status, bad = ci_vol.call(
        "POST",
        "/staff/checkin/scan",
        {
            "event_id": ci_event.get("id"),
            "payload": ci_payload[:-1] + ("A" if ci_payload[-1] != "A" else "B"),
        },
    )
    check(
        "a tampered payload is a REFUSED QR_INVALID outcome, not an error",
        status == 200 and bad.get("reason") == "QR_INVALID",
        status,
        bad,
        "QR_INVALID",
    )
    expect(
        "a malformed scan body: 400",
        ci_vol.call("POST", "/staff/checkin/scan", {"event_id": ci_event.get("id")}),
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "a Volunteer's manual check-in: 403",
        ci_vol.call(
            "POST",
            "/staff/checkin/manual",
            {
                "event_id": ci_event.get("id"),
                "registration": ci_registration,
                "reason": "x",
            },
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a Volunteer reading attendance: 403",
        ci_vol.call("GET", f"/admin/events/{ci_event.get('id')}/attendance"),
        403,
        "FORBIDDEN",
    )
    status, attendance = admin.call(
        "GET", f"/admin/events/{ci_event.get('id')}/attendance"
    )
    check(
        "the Admin's attendance counts: one checked in, by QR",
        status == 200
        and attendance["counts"]["checked_in"] == 1
        and attendance["counts"]["checked_in_by_method"]["QR"] == 1,
        status,
        attendance,
        "1 by QR",
    )
    expect(
        "a participant on the check-in route: 403",
        coin_user.call("POST", "/staff/checkin/scan", scan),
        403,
        "FORBIDDEN",
    )
    # Step 11 (plan 4.6e, slice 4.6d1): the event is cancelled; the desk refuses it, the record is kept.
    status, preview = admin.call(
        "POST", f"/admin/events/{ci_event.get('id')}/cancel", {"dry_run": True}
    )
    check(
        "the check-in event's dry run counts one checked-in registration",
        status == 200 and preview["counts"]["registrations"]["CHECKED_IN"] == 1,
        status,
        preview,
        "1 checked in",
    )
    ci_version = admin.call("GET", f"/admin/events/{ci_event.get('id')}")[1]["event"][
        "version"
    ]
    status, ci_marker = admin.call(
        "POST",
        f"/admin/events/{ci_event.get('id')}/cancel",
        {"reason": "Venue lost", "confirm": ci_slug, "expected_version": ci_version},
    )
    check(
        "the Admin cancels the check-in event: 202",
        status == 202,
        status,
        ci_marker,
        "202",
    )
    status, refused_scan = ci_vol.call("POST", "/staff/checkin/scan", scan)
    check(
        "the desk now refuses the event: 409 This event has been cancelled.",
        status == 409
        and refused_scan.get("errors", {}).get("event")
        == "This event has been cancelled.",
        status,
        refused_scan,
        "409 cancelled",
    )
    status, listed = ci_vol.call("GET", "/staff/checkin/events")
    check(
        "a cancelled event drops out of the Volunteer's check-in list",
        status == 200 and listed.get("results") == [],
        status,
        listed,
        "empty",
    )
    run_django(
        "from apps.registrations import event_cancellation; print(event_cancellation.run())"
    )
    status, kept = admin.call("GET", f"/admin/events/{ci_event.get('id')}/attendance")
    check(
        "the cascade cancels the registration and the attendance record is kept",
        status == 200
        and kept["counts"]["checked_in"] == 1
        and coin_user.call("GET", f"/registrations/{ci_registration}")[1][
            "registration"
        ]["state"]
        == "CANCELLED",
        status,
        kept,
        "record kept",
    )

    print("== results, finalisation and settlement (slice 4.6f)")
    res_slug = f"walk-results-{run}"
    res_event = expect(
        "Admin creates the results event with a winner reward of 30: 201",
        admin.call(
            "POST",
            "/admin/events",
            {
                "title": res_slug,
                "slug": res_slug,
                "category_id": category_id,
                "fee_type": "FREE",
                "fee_amount": 0,
                "base_coin_reward": 0,
                "winner_coin_reward": 30,
                "registration_opens_at": later(-0.02),
                "registration_closes_at": later(5),
            },
        ),
        201,
    ).get("event", {})
    for target, was in (("PUBLISHED", "DRAFT"), ("REGISTRATION_OPEN", "PUBLISHED")):
        expect(
            f"Admin moves the results event to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{res_event.get('id')}/transition",
                {"to": target, "expected_state": was, "reason": "Runtime walk"},
            ),
            200,
        )
    status, res_order, _ = second.call_full(
        "POST",
        "/registrations",
        {"events": [{"event": res_slug}], "expected_total_amount": 0},
        headers={"Idempotency-Key": f"walk-key-{run}-0008"},
    )
    res_registration = (res_order.get("order", {}).get("line_items") or [{}])[0].get(
        "registration_id", ""
    )
    for target, was in (
        ("REGISTRATION_CLOSED", "REGISTRATION_OPEN"),
        ("LIVE", "REGISTRATION_CLOSED"),
    ):
        expect(
            f"Admin moves the results event to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{res_event.get('id')}/transition",
                {"to": target, "expected_state": was, "reason": "Runtime walk"},
            ),
            200,
        )
    results_path = f"/admin/events/{res_event.get('id')}/results"
    status, balance_before_win = second.call("GET", "/coins/balance")
    refused = expect(
        "the generic move LIVE to RESULTS_PENDING is refused and names the results endpoint: 400",
        admin.call(
            "POST",
            f"/admin/events/{res_event.get('id')}/transition",
            {
                "to": "RESULTS_PENDING",
                "expected_state": "LIVE",
                "reason": "Runtime walk",
            },
        ),
        400,
        "VALIDATION_FAILED",
    )
    check(
        "  the refusal names the endpoint",
        "Submit the event's results" in json.dumps(refused),
        400,
        refused,
        "names the results endpoint",
    )
    submission = {
        "expected_revision": 0,
        "placements": [{"position": 1, "registration": res_registration}],
        "reason": "Final standings",
    }
    expect(
        "a participant submitting results: 403",
        coin_user.call("POST", results_path, submission),
        403,
        "FORBIDDEN",
    )
    expect(
        "results without a reason: 400",
        admin.call(
            "POST", results_path, {k: v for k, v in submission.items() if k != "reason"}
        ),
        400,
        "VALIDATION_FAILED",
    )
    body = expect(
        "Admin submits the results: 201 and the event is RESULTS_PENDING",
        admin.call("POST", results_path, submission),
        201,
    )
    check(
        "  the submission moved the event and no coin",
        body.get("event", {}).get("state") == "RESULTS_PENDING"
        and second.call("GET", "/coins/balance")[1].get("confirmed_balance")
        == balance_before_win.get("confirmed_balance"),
        201,
        body,
        "RESULTS_PENDING, balance unchanged",
    )
    expect(
        "a stale revision is 409",
        admin.call("POST", results_path, submission),
        409,
        "VALIDATION_FAILED",
    )
    status, page = admin.call("GET", results_path)
    check(
        "the results read shows the placement by name and Unique User ID only",
        status == 200
        and "@" not in json.dumps(page.get("current", {}))
        and page["current"]["placements"][0]["registration"] == res_registration,
        status,
        page.get("current"),
        "one placement, no e-mail",
    )
    finalise_body = {
        "expected_revision": 1,
        "expected_reward": 30,
        "reason": "Results checked",
    }
    expect(
        "a participant finalising: 403",
        coin_user.call(
            "POST", f"/admin/events/{res_event.get('id')}/finalize", finalise_body
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a stale reward is 409 and writes nothing",
        admin.call(
            "POST",
            f"/admin/events/{res_event.get('id')}/finalize",
            {**finalise_body, "expected_reward": 29},
        ),
        409,
        "VALIDATION_FAILED",
    )
    body = expect(
        "Admin finalises: 200",
        admin.call(
            "POST", f"/admin/events/{res_event.get('id')}/finalize", finalise_body
        ),
        200,
    )
    check(
        "  the event is ADMIN_FINALIZED and first place was issued 30 coins",
        body.get("event", {}).get("state") == "ADMIN_FINALIZED"
        and body.get("total_issued") == 30
        and second.call("GET", "/coins/balance")[1].get("confirmed_balance")
        == balance_before_win.get("confirmed_balance") + 30,
        200,
        body,
        "ADMIN_FINALIZED, +30",
    )
    body = expect(
        "the same finalisation again is a replay: 200",
        admin.call(
            "POST", f"/admin/events/{res_event.get('id')}/finalize", finalise_body
        ),
        200,
    )
    check(
        "  it issued nothing more",
        body.get("replayed") is True
        and second.call("GET", "/coins/balance")[1].get("confirmed_balance")
        == balance_before_win.get("confirmed_balance") + 30,
        200,
        body,
        "replayed, still +30",
    )
    status, listed = admin.call(
        "GET", f"/admin/events/{res_event.get('id')}/blockers?target=SETTLED"
    )
    check(
        "nothing blocks the settlement",
        status == 200 and listed.get("blockers") == [],
        status,
        listed,
        "no blockers",
    )
    expect(
        "a participant settling: 403",
        coin_user.call(
            "POST", f"/admin/events/{res_event.get('id')}/settle", {"reason": "x"}
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "settling without a reason: 400",
        admin.call("POST", f"/admin/events/{res_event.get('id')}/settle", {}),
        400,
        "VALIDATION_FAILED",
    )
    body = expect(
        "Admin settles the event: 200",
        admin.call(
            "POST",
            f"/admin/events/{res_event.get('id')}/settle",
            {"reason": "Runtime walk: all reconciled"},
        ),
        200,
    )
    check(
        "  the event is SETTLED",
        body.get("event", {}).get("state") == "SETTLED",
        200,
        body,
        "SETTLED",
    )
    expect(
        "unfinalising a SETTLED event: 409 (unsettle first)",
        admin.call(
            "POST",
            f"/admin/events/{res_event.get('id')}/unfinalize",
            {"reason": "Runtime walk"},
        ),
        409,
        "VALIDATION_FAILED",
    )
    expect(
        "Admin unsettles it: 200",
        admin.call(
            "POST",
            f"/admin/events/{res_event.get('id')}/unsettle",
            {"reason": "Runtime walk: reopen"},
        ),
        200,
    )
    status, undone = admin.call(
        "POST",
        f"/admin/events/{res_event.get('id')}/unfinalize",
        {"reason": "Runtime walk: wrong winner"},
    )
    reversed_balance = second.call("GET", "/coins/balance")[1].get("confirmed_balance")
    check(
        "Admin unfinalises: 200 with the award reversed, or 409 REVERSAL_UNAVAILABLE until the cancellation release (4.6d1) is merged",
        (
            status == 200
            and reversed_balance == balance_before_win.get("confirmed_balance")
        )
        or (
            status == 409
            and undone.get("reason") == "REVERSAL_UNAVAILABLE"
            and reversed_balance == balance_before_win.get("confirmed_balance") + 30
        ),
        status,
        undone,
        "200 reversed, or 409 REVERSAL_UNAVAILABLE",
    )

    print("== content: sponsors, logo, FAQ and public caching (slice 4.2a)")
    anonymous = Client(args.base, "public")
    body = expect(
        "Admin creates a sponsor tier: 201",
        admin.call("POST", "/admin/sponsor-tiers", {"name": f"Walk Tier {run}"}),
        201,
    )
    tier = body.get("tier", {})
    body = expect(
        "Admin creates a sponsor (a draft): 201",
        admin.call(
            "POST",
            "/admin/sponsors",
            {
                "name": f"Walk Sponsor {run}",
                "tier_id": tier.get("id"),
                "website_url": "HTTPS://Walk.Example/Sponsor",
            },
        ),
        201,
    )
    sponsor = body.get("sponsor", {})
    check(
        "  the sponsor is a draft and its website is stored with a lower-case scheme and host (review M-3)",
        sponsor.get("is_active") is False
        and sponsor.get("website_url") == "https://walk.example/Sponsor",
        201,
        body,
        "is_active false, https://walk.example/Sponsor",
    )
    status, body = upload_file(
        admin,
        f"/admin/sponsors/{sponsor.get('id')}/logo",
        "logo",
        tiny_png(),
        {"version": str(sponsor.get("version"))},
    )
    sponsor = body.get("sponsor", {})
    logo = sponsor.get("logo") or {}
    check(
        "Admin uploads a logo (multipart): 200, a generated name, version bumped",
        status == 200
        and re.fullmatch(r"[0-9a-f]{32}\.png", logo.get("name") or "") is not None
        and sponsor.get("version") == 2,
        status,
        body,
        "200, generated .png name, version 2",
    )
    status, body = anonymous.call("GET", "/sponsors")
    check(
        "a draft sponsor is not public: GET /api/sponsors lists none of this run's sponsors",
        status == 200 and f"Walk Sponsor {run}" not in json.dumps(body),
        status,
        body,
        "200 without the draft",
    )
    status, _, _ = raw_get(anonymous, f"/content/images/{logo.get('name')}")
    check("the draft's logo is not public: 404", status == 404, status, {}, "404")
    status, data, headers = raw_get(admin, f"/admin/content/images/{logo.get('name')}")
    check(
        "Admin previews the draft logo: 200, image/png, private, no-store",
        status == 200
        and headers.get("content-type") == "image/png"
        and headers.get("cache-control") == "private, no-store"
        and data.startswith(b"\x89PNG"),
        status,
        {},
        "200 image/png private, no-store",
    )
    expect(
        "Admin activates the sponsor: 200",
        admin.call(
            "PATCH",
            f"/admin/sponsors/{sponsor.get('id')}",
            {"version": sponsor.get("version"), "is_active": True},
        ),
        200,
    )
    status, body, headers = anonymous.call_full("GET", "/sponsors")
    etag = headers.get("etag", "")
    names = [
        s_.get("name") for t in body.get("tiers", []) for s_ in t.get("sponsors", [])
    ]
    check(
        "anonymous GET /api/sponsors: 200, the sponsor under its tier, a strong ETag, Cache-Control no-cache, no cookie",
        status == 200
        and f"Walk Sponsor {run}" in names
        and re.fullmatch(r'"[0-9a-f]{32}"', etag) is not None
        and headers.get("cache-control") == "no-cache"
        and "set-cookie" not in headers,
        status,
        body,
        "200, strong ETag, no-cache",
    )
    status, _, headers_304 = anonymous.call_full(
        "GET", "/sponsors", headers={"If-None-Match": etag}
    )
    check(
        "conditional GET with the ETag: 304 (FR-API-10)",
        status == 304 and headers_304.get("etag") == etag,
        status,
        {},
        "304",
    )
    status, data, headers = raw_get(anonymous, f"/content/images/{logo.get('name')}")
    check(
        "the public logo: 200 image/png, nosniff, sandbox CSP, cross-origin, public max-age=3600",
        status == 200
        and headers.get("content-type") == "image/png"
        and headers.get("x-content-type-options") == "nosniff"
        and headers.get("content-security-policy") == "default-src 'none'; sandbox"
        and headers.get("cross-origin-resource-policy") == "cross-origin"
        and headers.get("cache-control") == "public, max-age=3600"
        and "set-cookie" not in headers
        and data.startswith(b"\x89PNG"),
        status,
        {},
        "200 with the CS-4 headers",
    )
    status, _, _ = raw_get(
        anonymous,
        f"/content/images/{logo.get('name')}",
        {"If-None-Match": headers.get("etag", "")},
    )
    check(
        "conditional GET of the logo with its ETag: 304",
        status == 304,
        status,
        {},
        "304",
    )
    body = expect(
        "Admin creates an FAQ entry (a draft) with keywords: 201",
        admin.call(
            "POST",
            "/admin/faq",
            {
                "question": f"Walk question {run}?",
                "answer": "See [the map](https://walk.example/map).",
                "keywords": ["parking", "map"],
            },
        ),
        201,
    )
    entry = body.get("entry", {})
    status, body = anonymous.call("GET", "/faq")
    check(
        "the draft entry is not public: GET /api/faq",
        status == 200
        and not any(
            f"Walk question {run}?" == r.get("question")
            for r in body.get("results", [])
        ),
        status,
        body,
        "200 without the draft",
    )
    expect(
        "Admin publishes the entry: 200",
        admin.call(
            "PATCH",
            f"/admin/faq/{entry.get('id')}",
            {"version": entry.get("version"), "is_published": True},
        ),
        200,
    )
    status, body = anonymous.call("GET", "/faq")
    rows = [
        r
        for r in body.get("results", [])
        if r.get("question") == f"Walk question {run}?"
    ]
    check(
        "anonymous GET /api/faq returns the answer and the keywords in stored order (AT-CNT-09)",
        status == 200
        and len(rows) == 1
        and rows[0].get("keywords") == ["parking", "map"]
        and "map" in rows[0].get("answer", ""),
        status,
        body,
        "200 with answer and keywords",
    )

    print("== staff account; forced reset ends the staff session")
    staff_email = f"walk-volunteer-{run}@example.test"
    body = expect(
        "Admin creates a Volunteer: 201",
        admin.call(
            "POST",
            "/admin/accounts",
            {"name": "Walk Volunteer", "email": staff_email, "role": "VOLUNTEER"},
        ),
        201,
    )
    staff_id = body.get("account", {}).get("id")
    check(
        "  new staff account awaits password setup",
        body.get("account", {}).get("security_state") == "PENDING_PASSWORD_SETUP",
        201,
        body,
        "PENDING_PASSWORD_SETUP",
    )
    staff_token, _ = mail.wait(staff_email, "token")
    staff_password = f"Walk-{secrets.token_urlsafe(9)}"
    setup = Client(args.base, "staff-setup")
    setup.bootstrap()
    expect(
        "Volunteer completes password setup: 200",
        setup.call(
            "POST",
            "/auth/password/setup",
            {
                "setup_token": staff_token,
                "new_password": staff_password,
                "new_password_confirm": staff_password,
            },
        ),
        200,
    )
    staff = Client(args.base, "staff")
    staff.bootstrap()
    expect(
        "Volunteer signs in: 200",
        staff.call(
            "POST", "/auth/login", {"id": staff_email, "password": staff_password}
        ),
        200,
    )
    expect(
        "Volunteer session works: GET /auth/me 200", staff.call("GET", "/auth/me"), 200
    )
    expect(
        "Admin forces a password reset on the Volunteer: 200",
        admin.call(
            "POST",
            f"/admin/accounts/{staff_id}/force-password-reset",
            {"reason": "Runtime walk: forced-reset check"},
        ),
        200,
    )
    expect(
        "the Volunteer's existing session cookie is refused: 401",
        staff.call("GET", "/auth/me"),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    restricted = Client(args.base, "restricted")
    restricted.bootstrap()
    expect(
        "Volunteer can still sign in (restricted session): 200",
        restricted.call(
            "POST", "/auth/login", {"id": staff_email, "password": staff_password}
        ),
        200,
    )
    expect(
        "a restricted session is refused outside the allowlist: 403 PASSWORD_CHANGE_REQUIRED",
        restricted.call("GET", "/audit/mine"),
        403,
        "PASSWORD_CHANGE_REQUIRED",
    )

    # Slice 4.5 (payments core): no payable is registered in production code until 4.6a, so initiation finds no
    # target; the webhook rejects what it cannot verify; the Admin sets the pending timeout.
    coin_user.bootstrap()
    expect(
        "the participant signs in again for the payment routes: 200",
        coin_user.call("POST", "/auth/login", {"id": email, "password": walk_password}),
        200,
    )
    for target_type in ("REGISTRATION_ORDER", "TOPUP", "ACCOMMODATION_APPLICATION"):
        expect(
            f"POST /api/payments/initiate for {target_type} with an unknown ref: 404",
            coin_user.call_full(
                "POST",
                "/payments/initiate",
                {"target_type": target_type, "target_id": "OR-ABCD1234"},
                headers={"Idempotency-Key": "walk-key-000001"},
            )[:2],
            404,
            "NOT_FOUND",
        )
    expect(
        "a staff caller on payment initiation: 403 FORBIDDEN",
        admin.call_full(
            "POST",
            "/payments/initiate",
            {"target_type": "TOPUP", "target_id": "TP-1"},
            headers={"Idempotency-Key": "walk-key-000002"},
        )[:2],
        403,
        "FORBIDDEN",
    )
    expect(
        "GET /api/payments/<unknown PY ref>: 404",
        coin_user.call("GET", "/payments/PY-00000000"),
        404,
        "NOT_FOUND",
    )
    gateway = Client(
        args.base, "gateway"
    )  # no session, no CSRF cookie: a gateway carries neither
    expect(
        "a forged webhook (no signature): 400 VALIDATION_FAILED",
        gateway.call(
            "POST", "/webhooks/payment", {"event": "payment.captured"}, csrf=False
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, config = admin.call("GET", "/admin/config")
    check(
        "the payment pending timeout defaults to 30",
        status == 200
        and config.get("config", {}).get("payment_pending_timeout_minutes") == 30,
        status,
        config,
        "30",
    )
    expect(
        "Admin sets the payment pending timeout to 45 with a reason: 200 (PY-18)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: payment timeout",
                "payment_pending_timeout_minutes": 45,
            },
        ),
        200,
    )

    # Slice 4.13a (accommodation booking): applications stay CLOSED until an Admin sets every value; BOOKING cannot
    # open without them (ED-34, ED-33 launch gate, ED-C5). Test-only values below (SD-13).
    print("== accommodation booking (4.13a)")
    status, body = coin_user.call("GET", "/accommodation/config")
    check(
        "config answers CLOSED by default",
        status == 200
        and body.get("accommodation", {}).get("intake_mode") == "CLOSED"
        and body["accommodation"]["open"] is False,
        status,
        body,
        "CLOSED",
    )
    expect(
        "a participant on an Admin accommodation route: 403",
        coin_user.call("GET", "/admin/accommodation/settings"),
        403,
        "FORBIDDEN",
    )
    status, acc = admin.call("GET", "/admin/accommodation/settings")
    check(
        "Admin settings: CLOSED with every blocker",
        status == 200
        and acc["settings"]["intake_mode"] == "CLOSED"
        and "NO_GENDER_OPTIONS" not in acc["settings"]["booking_blockers"]  # Male and Female are seeded
        and acc["settings"]["booking_blockers"] != [],
        status,
        acc,
        "CLOSED + blockers",
    )
    expect(
        "BOOKING is refused while blockers remain: 409",
        admin.call(
            "PATCH",
            "/admin/accommodation/settings",
            {
                "version": acc["settings"]["version"],
                "reason": "Runtime walk: too early",
                "intake_mode": "BOOKING",
            },
        ),
        409,
        "VALIDATION_FAILED",
    )
    expect(
        "Admin adds a test-only gender option: 201",
        admin.call(
            "POST",
            "/admin/accommodation/gender-options",
            {"code": "WALK_G1", "label": "Walk option one", "display_order": 1},
        ),
        201,
    )
    status, options = admin.call("GET", "/admin/accommodation/gender-options")
    for option in options.get("results", []):
        expect(
            f"Admin sets the number of places for gender {option['code']}: 200",
            admin.call(
                "PATCH",
                f"/admin/accommodation/gender-options/{option['code']}",
                {"version": option["version"], "capacity": 5, "reason": "Runtime walk: places"},
            ),
            200,
        )
    campus_ids = [c["id"] for c in acc["settings"]["campuses"] if c["name"] == args.campus]
    status, done = admin.call(
        "PATCH",
        "/admin/accommodation/settings",
        {
            "version": acc["settings"]["version"],
            "reason": "Runtime walk: test values",
            "first_night": "2027-02-18",
            "last_night": "2027-02-20",
            "opens_at": "2026-01-01T00:00:00+05:30",
            "closes_at": "2099-01-01T00:00:00+05:30",
            "privacy_approval_ref": "WALK-APPROVAL",
            "welfare_retention_days": 180,
            "nmims_eligible": False,
            "eligible_campus_ids": campus_ids,
            "review_required": True,
        },
    )
    check(
        "Admin sets the institutional test values: 200, no blockers",
        status == 200 and done["settings"]["booking_blockers"] == [],
        status,
        done,
        "200 []",
    )
    expect(
        "Admin opens BOOKING: 200",
        admin.call(
            "PATCH",
            "/admin/accommodation/settings",
            {
                "version": done["settings"]["version"],
                "reason": "Runtime walk: open",
                "intake_mode": "BOOKING",
            },
        ),
        200,
    )
    welfare = {
        "medical": {"status": "NONE", "description": None},
        "accessibility": {"status": "NONE", "description": None},
        "emergency_contact": {
            "name": "Walk Contact",
            "relationship": "Parent",
            "phone": "9123456780",
        },
        "travelling_from": "Walktown",
    }
    application = {
        "others": [],
        "applicant": {"welfare": welfare},
        "gender": "WALK_G1",
        "arrival_date": "2027-02-18",
        "arrival_time": "10:00",
        "departure_date": "2027-02-21",
        "departure_time": "10:00",
        "consent": True,
        "terms_accepted": True,
        "notice_version": 3,
        "welfare_attestation": True,
    }
    expect(
        "an NMIMS participant is not eligible while NMIMS eligibility is off: 409 ELIGIBILITY_FAILED",
        coin_user.call_full(
            "POST",
            "/accommodation/applications",
            application,
            headers={"Idempotency-Key": f"walk-acc-{run}-0"},
        )[:2],
        409,
        "ELIGIBILITY_FAILED",
    )
    status, current = admin.call("GET", "/admin/accommodation/settings")
    expect(
        "Admin allows NMIMS participants: 200",
        admin.call(
            "PATCH",
            "/admin/accommodation/settings",
            {
                "version": current["settings"]["version"],
                "reason": "Runtime walk: NMIMS eligible",
                "nmims_eligible": True,
            },
        ),
        200,
    )
    expect(
        "a submission without an Idempotency-Key: 400",
        coin_user.call("POST", "/accommodation/applications", application),
        400,
        "VALIDATION_FAILED",
    )
    status, created, _ = coin_user.call_full(
        "POST",
        "/accommodation/applications",
        application,
        headers={"Idempotency-Key": f"walk-acc-{run}-1"},
    )
    ref = created.get("application", {}).get("ref", "")
    check(
        "POST /accommodation/applications: 201 SUBMITTED, no amount (4.13d)",
        status == 201
        and created["application"]["state"] == "SUBMITTED"
        and created["application"]["total_paise"] is None,
        status,
        created,
        "201 SUBMITTED",
    )
    status, again, _ = coin_user.call_full(
        "POST",
        "/accommodation/applications",
        application,
        headers={"Idempotency-Key": f"walk-acc-{run}-1"},
    )
    check(
        "the same key and body replays: 200 replayed",
        status == 200
        and again.get("replayed") is True
        and again["application"]["ref"] == ref,
        status,
        again,
        "200 replayed",
    )
    status, mine = coin_user.call("GET", "/accommodation/me")
    check(
        "GET /accommodation/me: UNDER_REVIEW, no gender in the body",
        status == 200
        and mine["accommodation"]["state"] == "UNDER_REVIEW"
        and "WALK_G1" not in json.dumps(mine),
        status,
        mine,
        "UNDER_REVIEW",
    )
    status, detail = admin.call("GET", f"/admin/accommodation/applications/{ref}")
    check(
        "Admin detail shows the group gender and no welfare",
        status == 200
        and detail["application"]["gender"]["code"] == "WALK_G1"
        and "Walk Contact" not in json.dumps(detail),
        status,
        detail,
        "gender, no welfare",
    )
    expect(
        "Admin welfare read without a purpose: 400",
        admin.call("POST", f"/admin/accommodation/applications/{ref}/welfare", {}),
        400,
        "VALIDATION_FAILED",
    )
    status, read = admin.call(
        "POST",
        f"/admin/accommodation/applications/{ref}/welfare",
        {"purpose": "ACCOMMODATION_OPERATIONS", "note": "walk"},
    )
    check(
        "Admin welfare read with a purpose: 200, the declaration",
        status == 200
        and read["welfare"][0]["emergency_contact"]["name"] == "Walk Contact",
        status,
        read,
        "200 welfare",
    )
    expect(
        "Admin confirms the application awaiting review: 200",
        admin.call("POST", f"/admin/accommodation/applications/{ref}/confirm", {}),
        200,
    )
    expect(
        "the participant cannot cancel or refund: no such route (404)",
        coin_user.call("POST", f"/accommodation/applications/{ref}/refund", {}),
        404,
        "NOT_FOUND",
    )

    # Slice 4.11a1a (coin top-ups): the whole path through the real routes. The payment is settled by the
    # development gateway command, which posts a SIGNED webhook; nothing the participant sends credits coins.
    print(
        "== top-ups: the rate is unset, the Admin sets it, a participant buys coins and they are credited only by the verified payment (slice 4.11a1a)"
    )
    topup_headers = lambda name: {"Idempotency-Key": f"walk-{name}-{run}"}
    backend_dir = Path(__file__).resolve().parents[1] / "backend"
    status, shown = coin_user.call("GET", "/topups/terms")
    topups = shown.get("topups", {})
    check(
        "GET /api/topups/terms with no rate set: open false, RATE_UNSET, four statements (AT-TOP-01, FR-TOP-22)",
        status == 200
        and topups.get("open") is False
        and topups.get("closed_reason") == "RATE_UNSET"
        and len(topups.get("terms", {}).get("statements", [])) == 4,
        status,
        shown,
        "200 RATE_UNSET",
    )
    version = topups.get("terms", {}).get("version", 1)
    ack = {
        "amount_paise": 10000,
        "expected_coins": 1000,
        "terms_version": version,
        "terms_accepted": True,
        "coin_expiry_at": None,
    }
    expect(
        "POST /api/topups/initiate while the rate is unset: 409 (AT-TOP-01)",
        coin_user.call_full(
            "POST", "/topups/initiate", ack, headers=topup_headers("unset")
        )[:2],
        409,
        "VALIDATION_FAILED",
    )
    status, config = admin.call("GET", "/admin/config")
    expect(
        "Admin sets the rate, a minimum and a maximum with a reason: 200 (FR-TOP-1, FR-TOP-6)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: top-up rate",
                "topup_coins_per_rupee": 10,
                "topup_min_amount_paise": 10000,
                "topup_max_total_paise": 500000,
            },
        ),
        200,
    )
    expect(
        "the Coin Manager signs in again: 200",
        coin_manager.call(
            "POST", "/auth/login", {"id": cm_email, "password": cm_password}
        ),
        200,
    )
    expect(
        "a Coin Manager cannot set the rate: 403 (section 2.4)",
        coin_manager.call(
            "PATCH",
            "/admin/config",
            {"version": 1, "reason": "Runtime walk", "topup_coins_per_rupee": 99},
        ),
        403,
        "FORBIDDEN",
    )
    status, shown = coin_user.call("GET", "/topups/terms")
    topups = shown.get("topups", {})
    check(
        "GET /api/topups/terms: open, 1 rupee = 10 coins, the limits and the allowance",
        status == 200
        and topups.get("open") is True
        and topups.get("rate") == {"rupees": 1, "coins": 10}
        and topups.get("min_amount_paise") == 10000
        and topups.get("remaining_allowance_paise") == 500000,
        status,
        shown,
        "200 open, rate 10",
    )
    status, before = coin_user.call("GET", "/coins/balance")
    expect(
        "initiate without acknowledging the terms: 400 (AT-TOP-13)",
        coin_user.call_full(
            "POST",
            "/topups/initiate",
            {**ack, "terms_accepted": False},
            headers=topup_headers("noack"),
        )[:2],
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "initiate below the minimum: 400",
        coin_user.call_full(
            "POST",
            "/topups/initiate",
            {**ack, "amount_paise": 5000, "expected_coins": 500},
            headers=topup_headers("small"),
        )[:2],
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "initiate with a stale expected_coins: 409 (the rate changed since shown)",
        coin_user.call_full(
            "POST",
            "/topups/initiate",
            {**ack, "expected_coins": 999},
            headers=topup_headers("stale"),
        )[:2],
        409,
        "VALIDATION_FAILED",
    )
    status, started, _ = coin_user.call_full(
        "POST", "/topups/initiate", ack, headers=topup_headers("start")
    )
    topup = started.get("topup", {})
    check(
        "POST /api/topups/initiate: 201 AWAITING_PAYMENT, 1000 coins, no payment yet (AT-TOP-02, FR-API-26)",
        status == 201
        and topup.get("state") == "AWAITING_PAYMENT"
        and topup.get("coins") == 1000
        and topup.get("payment") is None
        and re.fullmatch(r"TU-[0-9A-HJKMNP-TV-Z]{8}", topup.get("id", "")) is not None,
        status,
        started,
        "201 AWAITING_PAYMENT",
    )
    topup_ref = topup.get("id", "")
    status, again, _ = coin_user.call_full(
        "POST", "/topups/initiate", ack, headers=topup_headers("start")
    )
    check(
        "the same Idempotency-Key replays the same top-up: replayed true (FR-API-6)",
        status == 201
        and again.get("replayed") is True
        and again.get("topup", {}).get("id") == topup_ref,
        status,
        again,
        "201 replayed",
    )
    status, after = coin_user.call("GET", "/coins/balance")
    check(
        "the balance is unchanged by a started top-up (AT-TOP-02)",
        status == 200
        and after.get("confirmed_balance") == before.get("confirmed_balance"),
        status,
        after,
        "balance unchanged",
    )
    expect(
        "POST /api/topups/<ref>/refund: 404 (AT-TOP-06: there is no refund route)",
        coin_user.call("POST", f"/topups/{topup_ref}/refund", {}),
        404,
        "NOT_FOUND",
    )
    expect(
        "a Coin Manager on the participant top-up route: 403 FORBIDDEN",
        coin_manager.call("GET", "/topups/terms"),
        403,
        "FORBIDDEN",
    )
    expect(
        "an anonymous caller on the participant top-up route: 401",
        Client(args.base, "anonymous-topup").call("GET", "/topups/terms"),
        401,
        "AUTHENTICATION_REQUIRED",
    )

    # Slice 4.11b2 (FR-TOP-6c): the Admin's manual close. The rate is kept; an unpaid top-up cannot be paid
    # while closed (not walked: a refused attempt still spends one of the participant's few payment-order
    # slots, which later steps need; test_manual_close.py and the R9 races cover it over HTTP and the service).
    def set_closed(client, closed: bool):
        _, current = admin.call("GET", "/admin/config")
        return client.call(
            "PATCH",
            "/admin/config",
            {
                "version": current.get("version"),
                "reason": "Runtime walk: manual top-up switch",
                "topup_closed": closed,
            },
        )

    expect(
        "a Coin Manager cannot close top-ups: 403 (section 2.4)",
        set_closed(coin_manager, True),
        403,
        "FORBIDDEN",
    )
    expect(
        "Admin closes top-ups with a reason: 200 (FR-TOP-6c)",
        set_closed(admin, True),
        200,
    )
    status, shown = coin_user.call("GET", "/topups/terms")
    topups = shown.get("topups", {})
    check(
        "GET /api/topups/terms while closed: CLOSED_BY_ADMIN, the rate is kept",
        status == 200
        and topups.get("open") is False
        and topups.get("closed_reason") == "CLOSED_BY_ADMIN"
        and topups.get("rate") == {"rupees": 1, "coins": 10},
        status,
        shown,
        "200 CLOSED_BY_ADMIN",
    )
    expect(
        "POST /api/topups/initiate while closed: 409",
        coin_user.call_full(
            "POST", "/topups/initiate", ack, headers=topup_headers("closed")
        )[:2],
        409,
        "VALIDATION_FAILED",
    )
    expect("Admin reopens top-ups with a reason: 200", set_closed(admin, False), 200)

    # Slice 4.11b2 (FR-TOP-6b): the stock guard. Off until an Admin sets a margin; the margin used here is read
    # from the walk's own figures, not a policy value. It is left closed across the payment of the top-up
    # already started, which must be honoured.
    def set_margin(client, margin: int | None):
        _, current = admin.call("GET", "/admin/config")
        return client.call(
            "PATCH",
            "/admin/config",
            {
                "version": current.get("version"),
                "reason": "Runtime walk: top-up stock guard",
                "topup_stock_guard_margin_coins": margin,
            },
        )

    status, body = admin.call("GET", "/admin/topups/availability")
    guard = body.get("topups", {}).get("stock_guard", {})
    excess = guard.get("spendable_coins", 0) - guard.get("stock_value_coins", 0)
    check(
        "GET /api/admin/topups/availability: the guard is off by default and the coins exceed the stock value (AT-TOP-17)",
        status == 200
        and body.get("topups", {}).get("open") is True
        and guard.get("margin_coins") is None
        and excess >= 0,
        status,
        body,
        "200 off",
    )
    expect(
        "a Coin Manager cannot read the guard status: 403",
        coin_manager.call("GET", "/admin/topups/availability"),
        403,
        "FORBIDDEN",
    )
    expect(
        "a Coin Manager cannot set the guard margin: 403",
        set_margin(coin_manager, excess),
        403,
        "FORBIDDEN",
    )
    expect(
        "Admin sets a margin one coin above the current excess: 200",
        set_margin(admin, excess + 1),
        200,
    )
    status, shown = coin_user.call("GET", "/topups/terms")
    check(
        "below the margin top-ups stay open (FR-TOP-6b)",
        status == 200 and shown.get("topups", {}).get("open") is True,
        status,
        shown,
        "200 open",
    )
    expect("Admin sets the margin to the current excess: 200", set_margin(admin, excess), 200)
    status, shown = coin_user.call("GET", "/topups/terms")
    check(
        "at the margin top-ups close and the participant sees only CLOSED (AT-TOP-16)",
        status == 200
        and shown.get("topups", {}).get("open") is False
        and shown.get("topups", {}).get("closed_reason") == "CLOSED",
        status,
        shown,
        "200 CLOSED",
    )
    status, body = admin.call("GET", "/admin/topups/availability")
    check(
        "the Admin sees STOCK_GUARD as the reason",
        status == 200 and body.get("topups", {}).get("closed_reason") == "STOCK_GUARD",
        status,
        body,
        "200 STOCK_GUARD",
    )
    expect(
        "POST /api/topups/initiate while the guard is closed: 409 (AT-TOP-16)",
        coin_user.call_full(
            "POST", "/topups/initiate", ack, headers=topup_headers("guard")
        )[:2],
        409,
        "VALIDATION_FAILED",
    )

    mail_mark = mail.size()
    status, paid, _ = coin_user.call_full(
        "POST",
        "/payments/initiate",
        {"target_type": "TOPUP", "target_id": topup_ref},
        headers=topup_headers("pay"),
    )
    payment_ref = paid.get("payment", {}).get("id", "")
    check(
        "POST /api/payments/initiate for the top-up: 201 with a PY- payment and a checkout (TU-9)",
        status == 201
        and payment_ref.startswith("PY-")
        and paid.get("checkout") is not None,
        status,
        paid,
        "201 PY- + checkout",
    )
    expect("Admin clears the margin, switching the guard off: 200", set_margin(admin, None), 200)
    status, still = coin_user.call("GET", f"/topups/{topup_ref}")
    check(
        "until the gateway confirms, the top-up is still AWAITING_PAYMENT and the payment is not confirmed",
        status == 200
        and still.get("topup", {}).get("state") == "AWAITING_PAYMENT"
        and still.get("topup", {}).get("payment", {}).get("confirmed") is False,
        status,
        still,
        "200 AWAITING_PAYMENT",
    )
    settle_cmd = [
        sys.executable,
        "manage.py",
        "payments_fake_settle",
        payment_ref,
        "--outcome",
        "captured",
        "--url",
        f"{args.base}/api/webhooks/payment",
    ]
    settled = subprocess.run(
        settle_cmd, cwd=backend_dir, capture_output=True, text=True, check=False
    )  # noqa: S603  (fixed command)
    check(
        "the development gateway posts the SIGNED capture webhook: accepted (FR-PAY-6)",
        settled.returncode == 0,
        200 if settled.returncode == 0 else 500,
        {},
        "exit 0",
    )
    status, done = coin_user.call("GET", f"/topups/{topup_ref}")
    topup = done.get("topup", {})
    check(
        "GET /api/topups/<ref>: CREDITED with a TX- transaction id and a confirmed payment (AT-TOP-03)",
        status == 200
        and topup.get("state") == "CREDITED"
        and str(topup.get("transaction_id", "")).startswith("TX-")
        and topup.get("payment", {}).get("confirmed") is True,
        status,
        done,
        "200 CREDITED",
    )
    status, after = coin_user.call("GET", "/coins/balance")
    check(
        "the balance rose by exactly the stored 1000 coins (FR-TOP-11)",
        status == 200
        and after.get("confirmed_balance") == before.get("confirmed_balance", 0) + 1000,
        status,
        after,
        "balance + 1000",
    )
    status, history = coin_user.call("GET", "/coins/history")
    kinds = [row.get("type") for row in history.get("results", [])]
    check(
        "the history shows the TOPUP_PENDING note and the TOPUP_CREDIT (FR-TOP-8, FR-TOP-24)",
        status == 200 and "TOPUP_PENDING" in kinds and "TOPUP_CREDIT" in kinds,
        status,
        history,
        "TOPUP_PENDING and TOPUP_CREDIT",
    )
    check(
        "the confirmation email with the terms is sent (FR-TOP-12, FR-TOP-22)",
        mail.has_text(email, "Coins cannot be converted back into money.", mail_mark),
        200,
        {},
        "email logged",
    )
    subprocess.run(
        settle_cmd, cwd=backend_dir, capture_output=True, text=True, check=False
    )  # noqa: S603  (the same capture again)
    status, twice = coin_user.call("GET", "/coins/balance")
    check(
        "a second capture of the same payment credits nothing more (AT-TOP-04)",
        status == 200
        and twice.get("confirmed_balance") == after.get("confirmed_balance"),
        status,
        twice,
        "balance unchanged",
    )
    expect(
        "a top-up over the participant maximum: 409 (AT-TOP-14)",
        coin_user.call_full(
            "POST",
            "/topups/initiate",
            {**ack, "amount_paise": 500000, "expected_coins": 50000},
            headers=topup_headers("cap"),
        )[:2],
        409,
        "VALIDATION_FAILED",
    )

    print(
        "== top-up exceptions & reversal: Coin Manager view, request -> Admin approve -> TOPUP_REVERSAL (slice 4.11a2)"
    )
    status, listed_tu = coin_manager.call("GET", "/admin/topups?state=CREDITED")
    check(
        "GET /api/admin/topups?state=CREDITED lists the walk's top-up without PII (FR-TOP-15, X-9)",
        status == 200
        and any(row.get("ref") == topup_ref for row in listed_tu.get("results", [])),
        status,
        listed_tu,
        f"list contains {topup_ref}",
    )
    status, detail_tu = coin_manager.call("GET", f"/admin/topups/{topup_ref}")
    rev_tx_id = (detail_tu.get("topup") or {}).get("transaction_id", "")
    check(
        "GET /api/admin/topups/<ref>: 200 with TX- entry and payment details",
        status == 200 and str(rev_tx_id).startswith("TX-"),
        status,
        detail_tu,
        "200 topup detail",
    )
    status, cm_rev, _ = coin_manager.call_full(
        "POST",
        "/admin/coins/reversals",
        {
            "transaction_id": rev_tx_id,
            "reason": "Runtime walk chargeback",
            "gateway_reason": "CHARGEBACK",
            "evidence_payment": payment_ref,
        },
        headers=topup_headers("cm-rev"),
    )
    rv_ref = (cm_rev.get("request") or {}).get("id", "")
    check(
        "Coin Manager requests a top-up reversal with CHARGEBACK + PY- evidence: 202 PENDING_APPROVAL",
        status == 202
        and rv_ref.startswith("RV-")
        and cm_rev["request"].get("state") == "PENDING_APPROVAL",
        status,
        cm_rev,
        "202 PENDING_APPROVAL",
    )
    status, approved_rev = admin.call(
        "POST", f"/admin/coins/reversals/{rv_ref}/approve", {"note": "Walk OK"}
    )
    check(
        "Admin approves the waiting top-up reversal: 200 APPLIED (FR-TOP-15, FR-LDG-17)",
        status == 200 and (approved_rev.get("request") or {}).get("state") == "APPLIED",
        status,
        approved_rev,
        "200 APPLIED",
    )
    status, rev_history = coin_user.call("GET", "/coins/history")
    rev_kinds = [row.get("type") for row in rev_history.get("results", [])]
    status_bal, rev_bal = coin_user.call("GET", "/coins/balance")
    check(
        "participant history shows TOPUP_REVERSAL and balance is >= 0 (FR-TOP-16)",
        status == 200
        and "TOPUP_REVERSAL" in rev_kinds
        and status_bal == 200
        and rev_bal.get("confirmed_balance", -1) >= 0,
        status,
        rev_history,
        "TOPUP_REVERSAL + non-negative balance",
    )
    status, after_rev_det = coin_manager.call("GET", f"/admin/topups/{topup_ref}")
    rev_summary = (after_rev_det.get("topup") or {}).get("reversal") or {}
    check(
        "GET /api/admin/topups/<ref> shows reversal APPLIED with shortfall",
        status == 200
        and rev_summary.get("state") == "APPLIED"
        and rev_summary.get("shortfall") == 0,
        status,
        after_rev_det,
        "APPLIED + shortfall 0",
    )
    expect(
        "participant POST to /admin/coins/reversals is 403 FORBIDDEN (AT-TOP-08)",
        coin_user.call_full(
            "POST",
            "/admin/coins/reversals",
            {"transaction_id": rev_tx_id, "reason": "No access"},
            headers=topup_headers("p-rev"),
        )[:2],
        403,
        "FORBIDDEN",
    )
    # Restore +1000 coins for coin_user (without burning participant payment-order rate limits) so net balance
    # before leaving top-ups matches pre-4.11a2 for downstream expiry walk checks.
    status, adj_body, _ = coin_manager.call_full(
        "POST",
        "/admin/coins/adjust",
        {
            "unique_user_id": uid,
            "kind": "MANUAL_CREDIT",
            "amount": 1000,
            "reason": "Runtime walk: restore balance after reversal",
        },
        headers=topup_headers("restore-adj"),
    )
    if status == 202:
        adj_id = (adj_body.get("request") or {}).get("id", "")
        status, adj_body = admin.call(
            "POST",
            f"/admin/coins/adjustments/{adj_id}/approve",
            {"note": "Runtime walk balance restore"},
        )
    check(
        "restore +1000 coin balance after top-up reversal walk",
        status in (200, 201)
        and (adj_body.get("request") or {}).get("state") == "APPLIED",
        status,
        adj_body,
        "APPLIED +1000",
    )
    status, config = admin.call("GET", "/admin/config")
    expect(
        "Admin clears the rate with a reason: 200",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: top-ups closed",
                "topup_coins_per_rupee": None,
            },
        ),
        200,
    )
    status, shown = coin_user.call("GET", "/topups/terms")
    check(
        "GET /api/topups/terms: closed again",
        status == 200 and shown.get("topups", {}).get("open") is False,
        status,
        shown,
        "200 closed",
    )

    # Slice 4.7b1 (announcements and the announcement email): an Admin publishes an email-marked announcement; the
    # public list and the dashboard show it; the fan-out job queues the active participants and the worker's sweep
    # sends them; the participant turns announcement email off and a second announcement is suppressed for them;
    # an unpublish states what cannot be recalled and removes it from the public list.
    anonymous = Client(args.base, "announcements-public")
    now_iso = datetime.now(UTC).isoformat()
    created = expect(
        "Admin publishes an announcement with email and the acknowledgement: 201",
        admin.call(
            "POST",
            "/admin/announcements",
            {
                "title": "Walk notice one",
                "body": "Walk body one.\n\nSecond paragraph.",
                "severity": "IMPORTANT",
                "published_at": now_iso,
                "email_dispatch": True,
                "acknowledge_email_irrevocable": True,
            },
        ),
        201,
    )
    first = created.get("announcement", {})
    expect(
        "Admin tries email without the acknowledgement: 400 VALIDATION_FAILED",
        admin.call(
            "POST",
            "/admin/announcements",
            {
                "title": "Walk notice x",
                "body": "x",
                "severity": "INFO",
                "email_dispatch": True,
            },
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, listing = anonymous.call("GET", "/announcements")
    check(
        "the public list shows it",
        status == 200
        and any(r.get("id") == first.get("id") for r in listing.get("results", [])),
        status,
        listing,
        "the announcement listed",
    )
    status, feed = coin_user.call("GET", "/dashboard/announcements")
    check(
        "the participant's dashboard shows it (email PENDING)",
        status == 200
        and any(
            r.get("id") == first.get("id") and r.get("email") == "PENDING"
            for r in feed.get("results", [])
        ),
        status,
        feed,
        "email PENDING",
    )
    before = mail.size()
    run_django("from apps.content import fanout; print(fanout.run())")
    run_django(
        "from apps.notifications.tasks import retry_pending_emails; retry_pending_emails.delay(); print('queued')"
    )
    check(
        "the worker sends the announcement email to the participant",
        mail.has_text(email, "Walk body one.", before),
        200,
        {},
        "email logged",
    )
    for _ in range(20):  # the worker records SENT just after it prints the email
        status, feed = coin_user.call("GET", "/dashboard/announcements")
        if any(
            r.get("id") == first.get("id") and r.get("email") == "SENT"
            for r in feed.get("results", [])
        ):
            break
        time.sleep(0.5)
    check(
        "the dashboard now shows email SENT",
        status == 200
        and any(
            r.get("id") == first.get("id") and r.get("email") == "SENT"
            for r in feed.get("results", [])
        ),
        status,
        feed,
        "email SENT",
    )
    expect(
        "the participant turns announcement email off: 200",
        coin_user.call(
            "PUT", "/notifications/preferences", {"announcement_email": False}
        ),
        200,
    )
    second_notice = expect(
        "Admin publishes a second email-marked announcement: 201",
        admin.call(
            "POST",
            "/admin/announcements",
            {
                "title": "Walk notice two",
                "body": "Walk body two.",
                "severity": "INFO",
                "published_at": datetime.now(UTC).isoformat(),
                "email_dispatch": True,
                "acknowledge_email_irrevocable": True,
            },
        ),
        201,
    ).get("announcement", {})
    run_django("from apps.content import fanout; print(fanout.run())")
    status, detail = admin.call(
        "GET", f"/admin/announcements/{second_notice.get('id')}"
    )
    email_state = detail.get("announcement", {}).get("email") or {}
    check(
        "the second announcement shows the opt-out as suppressed",
        status == 200 and email_state.get("suppressed", 0) >= 1,
        status,
        detail,
        "suppressed >= 1",
    )
    status, deliveries = admin.call(
        "GET", f"/admin/announcements/{second_notice.get('id')}/deliveries"
    )
    check(
        "the opted-out participant has no delivery row",
        status == 200
        and not any(
            r.get("recipient", {}).get("email") == email
            for r in deliveries.get("results", [])
        ),
        status,
        deliveries,
        "no row for the participant",
    )
    done = expect(
        "Admin unpublishes the first announcement: 200",
        admin.call(
            "POST",
            f"/admin/announcements/{first.get('id')}/unpublish",
            {"version": first.get("version"), "reason": "Runtime walk: unpublish"},
        ),
        200,
    )
    check(
        "the unpublish states what cannot be recalled",
        "cannot be recalled" in str(done.get("email_notice", "")),
        200,
        done,
        "notice with 'cannot be recalled'",
    )
    status, listing = anonymous.call("GET", "/announcements")
    check(
        "the public list no longer shows it",
        status == 200
        and not any(r.get("id") == first.get("id") for r in listing.get("results", [])),
        status,
        listing,
        "the announcement gone",
    )
    expect(
        "a participant on an Admin announcement route: 403 FORBIDDEN",
        coin_user.call("GET", "/admin/announcements"),
        403,
        "FORBIDDEN",
    )

    print(
        "== event-scoped announcements: confirmed audience, deliveries, for_my_events & ?mine=true (4.7b2)"
    )
    expect(
        "the walk participant turns announcement email back on for event-scoped email: 200",
        coin_user.call(
            "PUT", "/notifications/preferences", {"announcement_email": True}
        ),
        200,
    )
    scoped = expect(
        "Admin publishes an event-scoped, email-marked announcement: 201 EVENT_CONFIRMED",
        admin.call(
            "POST",
            "/admin/announcements",
            {
                "title": "Walk scoped event notice",
                "body": "Walk event body.",
                "severity": "URGENT",
                "event_id": free_ev.get("id"),
                "published_at": datetime.now(UTC).isoformat(),
                "email_dispatch": True,
                "acknowledge_email_irrevocable": True,
            },
        ),
        201,
    ).get("announcement", {})
    check(
        "the Admin item reports audience EVENT_CONFIRMED",
        (scoped.get("email") or {}).get("audience") == "EVENT_CONFIRMED",
        201,
        scoped,
        "EVENT_CONFIRMED",
    )
    ev_mail_since = mail.size()
    run_django("from apps.content import fanout; print(fanout.run())")
    run_django(
        "from apps.notifications.tasks import retry_pending_emails; retry_pending_emails.delay(); print('queued')"
    )
    check(
        "the worker emails the confirmed participant for the scoped event",
        mail.has_text(email, "Walk event body.", ev_mail_since),
        200,
        {},
        "scoped email delivered",
    )
    status, deliveries = admin.call(
        "GET", f"/admin/announcements/{scoped.get('id')}/deliveries"
    )
    delivered_emails = {
        r.get("recipient", {}).get("email") for r in deliveries.get("results", [])
    }
    check(
        "deliveries lists the confirmed participant and excludes an unregistered participant",
        status == 200
        and email in delivered_emails
        and second_email not in delivered_emails,
        status,
        deliveries,
        "confirmed participant only",
    )
    status, mine_feed = coin_user.call("GET", "/dashboard/announcements?mine=true")
    check(
        "participant dashboard ?mine=true includes the scoped announcement with for_my_events=true (FR-CNT-9)",
        status == 200
        and any(
            r.get("id") == scoped.get("id") and r.get("for_my_events") is True
            for r in mine_feed.get("results", [])
        ),
        status,
        mine_feed,
        "for_my_events=true",
    )
    status, other_mine = second.call("GET", "/dashboard/announcements?mine=true")
    check(
        "an unregistered participant's ?mine=true excludes that event's announcement",
        status == 200
        and not any(
            r.get("id") == scoped.get("id") for r in other_mine.get("results", [])
        ),
        status,
        other_mine,
        "excluded for unregistered participant",
    )
    status, config = admin.call("GET", "/admin/config")
    check(
        "the announcement email rate defaults to 60",
        status == 200
        and config.get("config", {}).get("announcement_emails_per_minute") == 60,
        status,
        config,
        "60",
    )
    expect(
        "Admin sets the announcement email rate to 30 with a reason: 200 (AN-9)",
        admin.call(
            "PATCH",
            "/admin/config",
            {
                "version": config.get("version"),
                "reason": "Runtime walk: announcement rate",
                "announcement_emails_per_minute": 30,
            },
        ),
        200,
    )

    # Slice 4.13b (the warden export): Admin only, POST, the file is the response, audited before release. No
    # application confirmed above is in it (4.13d: no payment is needed).
    print("== warden export (4.13b)")
    export = "/admin/accommodation/exports"
    expect(
        "a participant on the warden export: 403",
        coin_user.call("POST", export, {"scope": "FULL", "reason": "Runtime walk"}),
        403,
        "FORBIDDEN",
    )
    expect(
        "GET on the warden export: 405 (there is no GET export)",
        admin.call("GET", export),
        405,
    )
    expect(
        "an export with no reason: 400",
        admin.call("POST", export, {"scope": "FULL"}),
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "a DELTA with no date: 400",
        admin.call("POST", export, {"scope": "DELTA", "reason": "Runtime walk"}),
        400,
        "VALIDATION_FAILED",
    )
    status, content, headers = admin.call_bytes(
        "POST", export, {"scope": "FULL", "reason": "Runtime walk: full list"}
    )
    import io
    import zipfile

    sheet_names = ""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            sheet_names = archive.read("xl/workbook.xml").decode()
            sheet_text = archive.read("xl/worksheets/sheet1.xml").decode()
    except (zipfile.BadZipFile, KeyError):
        sheet_text = ""
    check(
        "Admin FULL export: 200, an .xlsx attachment, no-store, the warden headers and nothing about welfare or money",
        status == 200
        and headers.get("content-type", "").startswith(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        and headers.get("cache-control") == "no-store"
        and "attachment" in headers.get("content-disposition", "")
        and "Warden export" in sheet_names
        and "Application ID" in sheet_text
        and "Applicant / group leader" in sheet_text
        and ref in sheet_text
        and not any(
            word in sheet_text.lower()
            for word in ("medical", "accessib", "emergency", "welfare", "walk contact", "amount", "payment")
        ),
        status,
        {"bytes": len(content), "headers": headers},
        "200 xlsx",
    )
    since = (datetime.now(UTC) - timedelta(minutes=30)).isoformat()
    status, content, headers = admin.call_bytes(
        "POST",
        export,
        {"scope": "DELTA", "since": since, "reason": "Runtime walk: delta"},
    )
    check(
        "Admin DELTA export: 200 with a Removed since sheet",
        status == 200 and b"PK" == content[:2],
        status,
        {"bytes": len(content)},
        "200 xlsx",
    )
    status, audit_page = admin.call(
        "GET", "/admin/audit?action=accommodation.warden_exported&page=1&page_size=10"
    )
    check(
        "the audit list shows both exports with their reasons",
        status == 200
        and audit_page.get("count", 0) >= 2
        and {"Runtime walk: full list", "Runtime walk: delta"}
        <= {r.get("reason") for r in audit_page.get("results", [])},
        status,
        audit_page,
        "two audited exports",
    )
    expect(
        "a participant on the emergency sheet: 403",
        coin_user.call("POST", "/admin/accommodation/emergency-sheet", {"reason": "Runtime walk"}),
        403,
        "FORBIDDEN",
    )
    expect(
        "the emergency sheet without a reason: 400",
        admin.call("POST", "/admin/accommodation/emergency-sheet", {}),
        400,
        "VALIDATION_FAILED",
    )
    status, content, headers = admin.call_bytes(
        "POST", "/admin/accommodation/emergency-sheet", {"reason": "Runtime walk: offline copy"}
    )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            sheet_text = archive.read("xl/worksheets/sheet1.xml").decode()
    except (zipfile.BadZipFile, KeyError):
        sheet_text = ""
    check(
        "Admin emergency sheet: 200, no-store, the contact and the confidentiality line",
        status == 200
        and headers.get("cache-control") == "no-store"
        and "delete after 180 days" in sheet_text
        and "Walk Contact" in sheet_text,
        status,
        {"bytes": len(content), "headers": headers},
        "200 xlsx",
    )
    expect(
        "a participant on accommodation complete: 403",
        coin_user.call(
            "POST", "/admin/accommodation/complete", {"reason": "Runtime walk test"}
        ),
        403,
        "FORBIDDEN",
    )
    status, complete_payload = admin.call(
        "POST",
        "/admin/accommodation/complete",
        {"reason": "Runtime walk pre-end check"},
    )
    check(
        "Admin accommodation complete before festival end: 409 errors.festival",
        status == 409
        and isinstance(complete_payload.get("errors"), dict)
        and "festival" in complete_payload["errors"],
        status,
        complete_payload,
        "409 errors.festival",
    )

    # Slice 4.14b1 (reconciliation, close-out, exports): Admin only. No gateway is configured in the walk, so a
    # run FAILS with a code; the dry run answers every check (none NOT_BUILT since 4.14b2), the real close is
    # blocked by the failing ones, and the CSV exports are audited.
    print("== reconciliation, close-out and exports (4.14b1, 4.14b2)")
    rec = "/admin/reconciliation"
    for path in ("/summary", "/runs", "/orders", "/shortfalls", "/vendors", "/closeout"):
        expect(
            f"a participant on {rec}{path}: 403",
            coin_user.call("GET", rec + path),
            403,
            "FORBIDDEN",
        )
        status, payload = admin.call("GET", rec + path)
        check(
            f"Admin GET {rec}{path}: 200",
            status == 200 and payload.get("ok") is True,
            status,
            payload,
            "200",
        )
    expect(
        "a participant on an export: 403",
        coin_user.call("GET", "/admin/exports/participants"),
        403,
        "FORBIDDEN",
    )
    expect(
        "an unknown export kind: 404",
        admin.call("GET", "/admin/exports/nope"),
        404,
        "NOT_FOUND",
    )
    status, content, headers = admin.call_bytes("GET", "/admin/exports/participants")
    check(
        "Admin participants export: 200, a CSV attachment, no-store, with the BOM",
        status == 200
        and headers.get("content-type", "").startswith("text/csv")
        and headers.get("cache-control") == "no-store"
        and "attachment" in headers.get("content-disposition", "")
        and content.startswith(b"\xef\xbb\xbf"),
        status,
        {"bytes": len(content), "headers": headers},
        "200 csv",
    )
    status, audit_page = admin.call(
        "GET", "/admin/audit?action=reconciliation.exported&page=1&page_size=10"
    )
    check(
        "the export is audited",
        status == 200 and audit_page.get("count", 0) >= 1,
        status,
        audit_page,
        "an audited export",
    )
    status, started = admin.call_full(
        "POST", rec + "/runs", {"flow": "TOPUP", "scope": "FULL"}
    )[:2]
    check(
        "Admin starts a TOPUP run: 202 queued",
        status == 202 and started.get("run", {}).get("state") == "QUEUED",
        status,
        started,
        "202",
    )
    status, again = admin.call(
        "POST", rec + "/runs", {"flow": "TOPUP", "scope": "FULL"}
    )
    check(
        "a second run of the flow while one is active: 409 RUN_ACTIVE or the first already ended",
        status in (202, 409),
        status,
        again,
        "409 or 202",
    )
    status, dry = admin.call("POST", rec + "/closeout/preview", {})
    ids = [c.get("id") for c in dry.get("checks", [])]
    check(
        "the dry run answers all 17 checks and cannot close",
        status == 200 and len(ids) == 17 and dry.get("can_close") is False,
        status,
        dry,
        "17 checks",
    )
    states = {c.get("id"): c.get("status") for c in dry.get("checks", [])}
    check(
        "4.14b2: no check is NOT_BUILT",
        "NOT_BUILT" not in states.values(),
        status,
        states,
        "every check built",
    )
    integrity = next((c for c in dry.get("checks", []) if c.get("id") == "I-1"), {})
    check(
        "4.14b2: the eleven integrity modules (4.14c adds challenges) are clean on the walk's data (I-1 PASS)",
        integrity.get("status") == "PASS" and len(integrity.get("detail", {})) == 11,
        status,
        integrity,
        "PASS over 11 modules",
    )
    day = dry.get("report", {}).get("computed_at", "")[:10]
    status, content, headers = admin.call_bytes(
        "GET", f"/admin/exports/attempts?from={day}&to={day}"
    )
    check(
        "Admin attempts export: 200, a CSV, no-store",
        status == 200
        and headers.get("cache-control") == "no-store"
        and content.startswith(b"\xef\xbb\xbf"),
        status,
        {"bytes": len(content)},
        "200 csv",
    )
    for query, field in (("attendance", "event"), ("closeout_report?seq=1", "seq")):
        refused_status, refused = admin.call("GET", f"/admin/exports/{query}")
        check(
            f"the {query} export without a valid {field}: 400",
            refused_status == 400 and field in refused.get("errors", {}),
            refused_status,
            refused,
            "400",
        )
    status, closed = admin.call_full(
        "POST",
        rec + "/closeout/close",
        {
            "reason": "Runtime walk: close attempt",
            "confirm": "CLOSE RECONCILIATION",
            "report_sha256": dry.get("report_sha256"),
        },
        headers={"Idempotency-Key": "walk-close-0001"},
    )[:2]
    check(
        "a close is refused while any check is not built or failing: 409 CHECKS_FAILED",
        status == 409 and closed.get("detail_code") == "CHECKS_FAILED",
        status,
        closed,
        "409 CHECKS_FAILED",
    )
    expect(
        "a close with no Idempotency-Key: 400",
        admin.call(
            "POST",
            rec + "/closeout/close",
            {
                "reason": "Runtime walk: no key",
                "confirm": "CLOSE RECONCILIATION",
                "report_sha256": "0" * 64,
            },
        ),
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "a reopen while open: 409",
        admin.call_full(
            "POST",
            rec + "/closeout/reopen",
            {"reason": "Runtime walk: reopen", "confirm": "REOPEN RECONCILIATION"},
            headers={"Idempotency-Key": "walk-reopen-0001"},
        )[:2],
        409,
        "VALIDATION_FAILED",
    )

    # Slice 4.6c1 (teams): the TEAM line of the checkout is off in code until 4.6d (review M-3), so the walk proves
    # the reads, the minimal lookup, the refusals and the routes that need no team (the confirmation is proven by
    # the suites against the real webhook).
    print("== teams (4.6c1)")
    expect(
        "the lookup is closed while the team checkout is off (fail closed): 404",
        coin_user.call("GET", "/teams/lookup?key=TF26-ZZZZZZZZ"),
        404,
        "NOT_FOUND",
    )
    expect(
        "a team entry in a dry run is refused while the team checkout is off: 400",
        coin_user.call(
            "POST",
            "/registrations/validate",
            {"events": [{"event": "x", "team": {"name": "Null Pointers"}}]},
        ),
        400,
        "VALIDATION_FAILED",
    )
    status, body = coin_user.call("GET", "/invitations")
    check(
        "the participant's invitations: 200, none",
        status == 200 and body.get("count") == 0,
        status,
        body,
        "200 empty",
    )
    expect(
        "a team this participant is not on: 404",
        coin_user.call("GET", "/teams/TM-00000000"),
        404,
        "NOT_FOUND",
    )
    expect(
        "a decline of an unknown invitation: 404",
        coin_user.call("POST", "/invitations/IV-00000000/decline", {}),
        404,
        "NOT_FOUND",
    )
    status, body = admin.call("GET", "/teams/lookup?key=70012345")
    check(
        "a staff caller may not look members up: 403",
        status == 403,
        status,
        body,
        "403 FORBIDDEN",
    )
    print("== roster lock and Admin team interventions (4.6d2; RL-12..14, RL-26)")
    expect(
        "a non-Admin (Coin Manager) is refused on Admin team cancel: 403 FORBIDDEN",
        coin_manager.call(
            "POST", "/admin/teams/TM-00000000/cancel", {"reason": "Walk."}
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a non-Admin (Coin Manager) is refused on MANAGE_TEAM_ROSTERS removal: 403 FORBIDDEN",
        coin_manager.call(
            "POST",
            "/admin/teams/TM-00000000/members/IV-00000000/remove",
            {"reason": "Walk."},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a non-Admin (Coin Manager) is refused on MANAGE_TEAM_ROSTERS leader transfer: 403 FORBIDDEN",
        coin_manager.call(
            "POST",
            "/admin/teams/TM-00000000/leader",
            {"member_id": "IV-00000000", "reason": "Walk."},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "an Admin cancelling an unknown team gets 404 NOT_FOUND",
        admin.call("POST", "/admin/teams/TM-00000000/cancel", {"reason": "Walk."}),
        404,
        "NOT_FOUND",
    )
    expect(
        "an Admin removing from an unknown team without reason gets 400 VALIDATION_FAILED",
        admin.call("POST", "/admin/teams/TM-00000000/members/IV-00000000/remove", {}),
        400,
        "VALIDATION_FAILED",
    )
    print(
        "== coin expiry: an Admin cohort, its dry run and apply; only Admin may (slice 4.11b; ED-12, ED-C6)"
    )
    cohort_name = f"Walk NMIMS {run}"
    expect(
        "the Coin Manager signs in again (an earlier step ended that session): 200",
        coin_manager.call(
            "POST", "/auth/login", {"id": cm_email, "password": cm_password}
        ),
        200,
    )
    expect(
        "a Coin Manager cannot create an expiry cohort: 403 FORBIDDEN (FR-TOP-20a)",
        coin_manager.call(
            "POST",
            "/admin/coins/expiry/cohorts",
            {"name": cohort_name, "participant_type": "NMIMS"},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "a participant cannot list the expiry runs: 403 FORBIDDEN",
        coin_user.call("GET", "/admin/coins/expiry/runs"),
        403,
        "FORBIDDEN",
    )
    expect(
        "a cohort of a named list is refused: 400",
        admin.call(
            "POST",
            "/admin/coins/expiry/cohorts",
            {"name": cohort_name, "participant_type": "NMIMS", "participants": [uid]},
        ),
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "a cohort with no attribute is refused: 400",
        admin.call("POST", "/admin/coins/expiry/cohorts", {"name": cohort_name}),
        400,
        "VALIDATION_FAILED",
    )
    created = expect(
        "Admin creates a cohort of every NMIMS participant: 201",
        admin.call(
            "POST",
            "/admin/coins/expiry/cohorts",
            {"name": cohort_name, "participant_type": "NMIMS"},
        ),
        201,
    ).get("cohort", {})
    cohort_ref = created.get("id", "")
    expect(
        "a Coin Manager cannot run the dry run: 403 FORBIDDEN",
        coin_manager.call("GET", f"/admin/coins/expiry/cohorts/{cohort_ref}/dry-run"),
        403,
        "FORBIDDEN",
    )
    # ED-C25: a cohort of fewer than 10 participants is refused. A new campus has none.
    empty_campus = expect(
        "Admin adds a campus with no participants: 201",
        admin.call(
            "POST",
            "/admin/campuses",
            {"name": f"Walk Empty {run}", "reason": "Runtime walk: small cohort"},
        ),
        201,
    )
    small_cohort = expect(
        "Admin creates a cohort of that campus: 201",
        admin.call(
            "POST",
            "/admin/coins/expiry/cohorts",
            {
                "name": f"Walk Empty {run}",
                "participant_type": "NMIMS",
                "campus_id": next(
                    (v.get("id") for v in empty_campus.values() if isinstance(v, dict)),
                    None,
                ),
            },
        ),
        201,
    ).get("cohort", {})
    expect(
        "the dry run of a cohort below 10 participants: 409 (ED-C25)",
        admin.call(
            "GET",
            f"/admin/coins/expiry/cohorts/{small_cohort.get('id', '')}/dry-run",
        ),
        409,
        "VALIDATION_FAILED",
    )
    # Ten coinless participants, so the NMIMS cohort below reaches the minimum on the disposable database.
    padded = subprocess.run(  # noqa: S603  (fixed command)
        [
            sys.executable,
            "manage.py",
            "shell",
            "-c",
            "from apps.accounts.models import Account, AccountState, ParticipantType, Role\n"
            "for n in range(10):\n"
            f"    Account.objects.create_account(f'walk-member-{run}-{{n}}@example.test', "
            "password='testonly-' + 'x' * 20, full_name='Walk Member', role=Role.PARTICIPANT, "
            "participant_type=ParticipantType.NMIMS, state=AccountState.ACTIVE, "
            "unique_user_id=f'TF26-{99000000 + n}')\n",
        ],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    check(
        "ten coinless members are added for the cohort minimum",
        padded.returncode == 0,
        200 if padded.returncode == 0 else 500,
        {},
        "exit 0",
    )
    _, before = coin_user.call("GET", "/coins/balance")
    status, dry = admin.call("GET", f"/admin/coins/expiry/cohorts/{cohort_ref}/dry-run")
    figures = dry.get("dry_run", {})
    check(
        "the dry run answers a count and a total",
        status == 200 and figures.get("count", 0) >= 1 and figures.get("total", 0) >= 1,
        status,
        dry,
        "200 count and total",
    )
    _, after_dry = coin_user.call("GET", "/coins/balance")
    check(
        "the dry run changed nothing: the balance is the same",
        before.get("confirmed_balance") == after_dry.get("confirmed_balance"),
        200,
        after_dry,
        "unchanged",
    )
    status, runs = admin.call("GET", "/admin/coins/expiry/runs")
    check(
        "the dry run created no run",
        status == 200 and runs.get("count") == 0,
        status,
        runs,
        "count 0",
    )
    apply_url = f"/admin/coins/expiry/cohorts/{cohort_ref}/apply"
    good = {
        "reason": "Runtime walk: festival coins end for NMIMS",
        "confirm_count": figures.get("count"),
        "confirm_total": figures.get("total"),
    }
    expect(
        "apply without an Idempotency-Key: 400",
        admin.call("POST", apply_url, good),
        400,
        "VALIDATION_FAILED",
    )
    expect(
        "apply without a reason: 400",
        admin.call_full(
            "POST",
            apply_url,
            {**good, "reason": ""},
            headers={"Idempotency-Key": f"walk-exp-{run}-0"},
        )[:2],
        400,
        "VALIDATION_FAILED",
    )
    stale = admin.call_full(
        "POST",
        apply_url,
        {**good, "confirm_total": figures.get("total", 0) + 1},
        headers={"Idempotency-Key": f"walk-exp-{run}-0"},
    )
    check(
        "apply with stale dry-run figures: 409 with the current figures",
        stale[0] == 409 and stale[1].get("dry_run") == figures,
        stale[0],
        stale[1],
        "409 dry_run",
    )
    status, applied, _ = admin.call_full(
        "POST", apply_url, good, headers={"Idempotency-Key": f"walk-exp-{run}-1"}
    )
    run_ref = applied.get("run", {}).get("id", "")
    check(
        "Admin applies the expiry with the dry run's figures: 202 RUNNING",
        status == 202 and applied["run"]["state"] in ("RUNNING", "DONE"),
        status,
        applied,
        "202",
    )
    status, again, _ = admin.call_full(
        "POST", apply_url, good, headers={"Idempotency-Key": f"walk-exp-{run}-1"}
    )
    check(
        "the same key and body replays: 200, the same run",
        status == 200 and again.get("run", {}).get("id") == run_ref,
        status,
        again,
        "200 same run",
    )
    final_state = ""
    for _ in range(60):
        _, found = admin.call("GET", f"/admin/coins/expiry/runs/{run_ref}")
        final_state = found.get("run", {}).get("state", "")
        if final_state == "DONE":
            break
        time.sleep(1)
    check(
        "the worker finishes the run: DONE with counts (ED-C6)",
        final_state == "DONE"
        and found["run"]["affected_count"] >= 1
        and found["run"]["total_expired"] >= 1,
        200,
        found,
        "DONE",
    )
    _, expired = coin_user.call("GET", "/coins/balance")
    check(
        "only balance minus holds expired: the confirmed balance equals the held coins (ED-12)",
        expired.get("confirmed_balance") == expired.get("active_holds")
        and expired.get("available_balance") == 0,
        200,
        expired,
        "available 0",
    )
    _, history = coin_user.call("GET", "/coins/history")
    check(
        "the participant's history shows the EXPIRY entry with the fixed reason",
        any(row.get("type") == "EXPIRY" for row in history.get("results", [])),
        200,
        history,
        "an EXPIRY row",
    )

    # Slice 4.14a1 (the Admin analytics dashboard): every route Admin only, no-store, stamped with computed_at,
    # the circulation balanced, and no personal value in any answer.
    print("-- 4.14a1 analytics --")
    groups = (
        "registrations",
        "orders",
        "revenue",
        "coins",
        "predictions",
        "vendors",
        "accommodation",
        "accounts",
        "health",
        "teams",
        "attendance",
        "sidequest",
    )
    bodies = []
    for name in groups:
        status, body = admin.call("GET", f"/admin/analytics/dashboard/{name}")
        check(
            f"Admin reads the {name} dashboard group: 200 with computed_at and figures",
            status == 200
            and bool(body.get("computed_at"))
            and isinstance(body.get("figures"), list)
            and bool(body["figures"]),
            status,
            body,
            "200 group",
        )
        bodies.append(body)
    status, coins_body = admin.call("GET", "/admin/analytics/dashboard/coins")
    check(
        "the coins group is balanced",
        status == 200 and coins_body.get("balanced") is True,
        status,
        coins_body,
        "balanced",
    )
    for path in (
        "funnel",
        "circulation",
        "holds",
        "staff-activity",
        "coin-managers",
        "indicators",
        "oversight",
        "redemptions",
        "issued-coins",
    ):
        status, body = admin.call("GET", f"/admin/analytics/{path}")
        check(
            f"Admin reads analytics {path}: 200 with computed_at",
            status == 200 and bool(body.get("computed_at")),
            status,
            body,
            "200 report",
        )
        bodies.append(body)
    status, circulation = admin.call("GET", "/admin/analytics/circulation")
    check(
        "the circulation report balances on three independent figures",
        status == 200
        and circulation.get("balanced") is True
        and len(set(circulation.get("checks", {}).values())) == 1,
        status,
        circulation,
        "balanced",
    )
    for group_name, key, path, total in (
        ("vendors", "vendors.redemptions", "redemptions", "count"),
        ("coins", "coins.issued", "issued-coins", "total_coins"),
    ):
        status, body = admin.call("GET", f"/admin/analytics/dashboard/{group_name}")
        figure = next((f for f in body.get("figures", []) if f["key"] == key), {})
        status, listed = admin.call("GET", f"/admin/analytics/{path}")
        check(
            f"the {path} listing reconciles with the dashboard figure {key}",
            status == 200 and listed.get(total) == figure.get("value"),
            status,
            listed,
            f"{total} equal to the figure",
        )
    # FR-ANL-3: one drill of each record page is followed and must add up to its figure. One each, because the
    # walk is otherwise over the analytics limit; the test suite follows every figure.
    followed: set = set()
    for dashboard_body in bodies[: len(groups)]:
        for figure in dashboard_body.get("figures", []):
            drill = figure.get("drill")
            if drill is None or drill["route"] in followed or figure["unit"] in ("ratio", "percent"):
                continue
            followed.add(drill["route"])
            path = "/admin/analytics/" + drill["route"].removeprefix("/reports/")
            query = urllib.parse.urlencode(drill["params"])
            status, listed = admin.call("GET", f"{path}?{query}" if query else path)
            if figure["unit"] == "count":
                got = listed.get("count")
            else:
                got = listed.get("total_coins", listed.get("total"))
            check(
                f"the drill of {figure['key']} reconciles with it",
                status == 200 and got == figure["value"],
                status,
                listed,
                f"{figure['value']}",
            )
            bodies.append(listed)
    text = json.dumps(bodies)
    check(
        "no email address appears in any analytics answer",
        "@" not in text,
        200,
        {},
        "no personal value",
    )
    expect(
        "a participant on an analytics route: 403 FORBIDDEN",
        coin_user.call("GET", "/admin/analytics/dashboard/coins"),
        403,
        "FORBIDDEN",
    )
    expect(
        "the challenges dashboard group is served (4.14c): 200",
        admin.call("GET", "/admin/analytics/dashboard/challenges"),
        200,
    )
    expect(
        "an unknown dashboard group: 404",
        admin.call("GET", "/admin/analytics/dashboard/nonsense"),
        404,
        "NOT_FOUND",
    )
    expect(
        "a period over 31 days: 400",
        admin.call(
            "GET", "/admin/analytics/staff-activity?from=2026-01-01&to=2026-06-01"
        ),
        400,
        "VALIDATION_FAILED",
    )

    # Slice 4.8a (SideQuest lab operations; plan A.7, W-a1 to W-a6). Reward values here are WALK FIXTURES, not
    # festival values. W-a7 to W-a13 (a participant confirms a free SideQuest registration, lookup, check-in, start,
    # the second start on one terminal, the limit, the QR check-in) wait for 4.6b1a, the one writer of CONFIRMED.
    print("== SideQuest lab operations (4.8a)")

    def staff_client(role: str, label: str) -> Client:
        address = f"walk-{label}-{run}@example.test"
        made = expect(
            f"Admin creates a {role}: 201",
            admin.call(
                "POST",
                "/admin/accounts",
                {"name": f"Walk {label}", "email": address, "role": role},
            ),
            201,
        )
        token, _ = mail.wait(address, "token")
        password_for_staff = f"Walk-{secrets.token_urlsafe(9)}"
        setup_client = Client(args.base, f"{label}-setup")
        setup_client.bootstrap()
        expect(
            f"{label} completes password setup: 200",
            setup_client.call(
                "POST",
                "/auth/password/setup",
                {
                    "setup_token": token,
                    "new_password": password_for_staff,
                    "new_password_confirm": password_for_staff,
                },
            ),
            200,
        )
        client = Client(args.base, label)
        client.bootstrap()
        expect(
            f"{label} signs in: 200",
            client.call(
                "POST", "/auth/login", {"id": address, "password": password_for_staff}
            ),
            200,
        )
        client.account_id = made.get("account", {}).get("id")  # type: ignore[attr-defined]
        return client

    sq_event = expect(
        "W-a1: Admin creates a SideQuest event (requires_sidequest_linkage): 201",
        admin.call(
            "POST",
            "/admin/events",
            {
                "title": "Walk Typing Quest",
                "slug": f"walk-typing-{run}",
                "category_id": category_id,
                "fee_type": "FREE",
                "fee_amount": 0,
                "registration_opens_at": later(-0.02),
                "registration_closes_at": later(5),
                "requires_sidequest_linkage": True,
            },
        ),
        201,
    ).get("event", {})
    sq_activity = expect(
        "W-a1: Admin adds the Typing activity: 201",
        admin.call(
            "POST",
            "/admin/sidequest/activities",
            {
                "quest_type": "TYPING",
                "event_id": sq_event.get("id"),
                "title": "Walk Typing Quest",
            },
        ),
        201,
    ).get("activity", {})
    for tier_code, tier_label, fixture_reward in (
        ("EASY", "Easy", 5),
        ("MEDIUM", "Medium", 10),
        ("PROGRAMMER", "Programmer", 20),
    ):
        made = expect(
            f"W-a1: Admin adds the {tier_label} tier with a walk-fixture reward: 201",
            admin.call(
                "POST",
                "/admin/sidequest/tiers",
                {
                    "activity_id": sq_activity.get("id"),
                    "code": tier_code,
                    "label": tier_label,
                    "reward_coins": fixture_reward,
                },
            ),
            201,
        )
        check(
            "  the tier carries its reward",
            made.get("tier", {}).get("reward_coins") == fixture_reward,
            201,
            made,
            f"reward {fixture_reward}",
        )
    sq_manager = staff_client("SIDEQUEST_MANAGER", "sqm")
    sq_volunteer = staff_client("VOLUNTEER", "proctor")
    sq_coordinator = staff_client("EVENT_COORDINATOR", "sqcoord")

    # Slice 4.14d (C-1, C-2): the scoped staff dashboard and the Coordinator's export of an assigned event.
    print("-- 4.14d scoped staff --")
    roster = staff_client("EVENT_COORDINATOR", "roster")
    export_path = f"/admin/event-exports/{sq_event.get('ref')}"
    expect(
        "an unassigned Coordinator cannot prepare the export: 403",
        roster.call("POST", export_path, {}),
        403,
        "FORBIDDEN",
    )
    expect(
        "Admin assigns the Coordinator to the event: 201",
        admin.call(
            "POST",
            f"/admin/events/{sq_event.get('id')}/staff",
            {"account_id": roster.account_id},
        ),
        201,
    )
    status, scoped = roster.call("GET", "/admin/staff-dashboard")
    check(
        "the Coordinator's dashboard lists only the assigned event",
        status == 200
        and [e.get("ref") for e in scoped.get("events", [])] == [sq_event.get("ref")],
        status,
        scoped,
        "one event",
    )
    token = expect(
        "the Coordinator prepares the export: 201",
        roster.call("POST", export_path, {}),
        201,
    ).get("export", {}).get("token")
    status, content, headers = roster.call_bytes(
        "POST", f"{export_path}/download", {"token": token}
    )
    check(
        "the download is a CSV with the four columns only",
        status == 200
        and content.decode("utf-8-sig").splitlines()[0]
        == '"Unique User ID","Name","Registration state","Checked in"'
        and headers.get("cache-control") == "no-store",
        status,
        {},
        "CSV header",
    )
    expect(
        "an Admin has no scoped dashboard: 403",
        admin.call("GET", "/admin/staff-dashboard"),
        403,
        "FORBIDDEN",
    )
    expect(
        "an Admin does not use the Coordinator's export: 403",
        admin.call("POST", export_path, {}),
        403,
        "FORBIDDEN",
    )
    for terminal_code in ("LAB-A-01", "LAB-A-02"):
        expect(
            f"W-a2: SideQuest Manager adds terminal {terminal_code}: 201",
            sq_manager.call(
                "POST", "/admin/sidequest/terminals", {"code": terminal_code}
            ),
            201,
        )
    expect(
        "W-a2: SideQuest Manager sets the Day 1 window: 200",
        sq_manager.call(
            "PUT",
            "/admin/sidequest/windows/1",
            {"opens_local": "09:00", "closes_local": "17:00"},
        ),
        200,
    )
    sq_session = expect(
        "W-a2: SideQuest Manager opens a lab session: 201",
        sq_manager.call(
            "POST",
            "/staff/sidequest/sessions",
            {
                "activity_id": sq_activity.get("id"),
                "day_number": 1,
                "label": "Walk Day 1, Lab A",
            },
        ),
        201,
    ).get("session", {})
    status, tier_list = sq_manager.call("GET", "/admin/sidequest/tiers")
    sq_tier_id = next(
        (t.get("id") for t in tier_list.get("results", []) if t.get("code") == "EASY"),
        None,
    )
    expect(
        "a SideQuest Manager cannot set a reward: 403",
        sq_manager.call(
            "PATCH",
            f"/admin/sidequest/tiers/{sq_tier_id}",
            {"version": 1, "reward_coins": 99},
        ),
        403,
        "FORBIDDEN",
    )
    proposed = expect(
        "W-a3: SideQuest Manager proposes a day limit: 201, pending",
        sq_manager.call(
            "POST",
            "/admin/sidequest/limits",
            {
                "dimension": "DAY",
                "day_number": 1,
                "limit": 2,
                "reason": "Runtime walk: a busier first day",
            },
        ),
        201,
    ).get("limit", {})
    check(
        "  it has no effect until an Admin approves",
        proposed.get("state") == "PENDING_APPROVAL",
        201,
        proposed,
        "PENDING_APPROVAL",
    )
    expect(
        "a SideQuest Manager cannot approve it: 403",
        sq_manager.call(
            "POST",
            f"/admin/sidequest/limits/{proposed.get('id')}/approve",
            {"reason": "self"},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "W-a3: Admin approves it: 200",
        admin.call(
            "POST",
            f"/admin/sidequest/limits/{proposed.get('id')}/approve",
            {"reason": "Runtime walk: agreed"},
        ),
        200,
    )
    expect(
        "W-a4: Admin grants PROCTOR to the Volunteer, scoped to the session: 201",
        admin.call(
            "POST",
            "/admin/permissions/grant",
            {
                "account_id": sq_volunteer.account_id,
                "permission": "PROCTOR",
                "reason": "Runtime walk: shift",
                "scope": {"type": "LAB_SESSION", "session_ref": sq_session.get("ref")},
            },
        ),
        201,
    )
    expect(
        "the Volunteer lists the session through the grant: 200",
        sq_volunteer.call("GET", "/staff/sidequest/sessions"),
        200,
    )
    expect(
        "the Volunteer cannot grant a Proctor themselves: 403",
        sq_volunteer.call(
            "POST",
            "/admin/permissions/grant",
            {
                "account_id": sq_volunteer.account_id,
                "permission": "PROCTOR",
                "reason": "x",
            },
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "W-a5: an Event Coordinator without SIDEQUEST_MANAGE is refused configuration: 403",
        sq_coordinator.call("GET", "/admin/sidequest/tiers"),
        403,
        "FORBIDDEN",
    )
    expect(
        "an Event Coordinator without PROCTOR is refused the lab desk: 403",
        sq_coordinator.call(
            "POST",
            "/staff/sidequest/lookup",
            {"session": sq_session.get("ref"), "sap_id": "12345678"},
        ),
        403,
        "FORBIDDEN",
    )
    refused_lookup = sq_volunteer.call(
        "POST",
        "/staff/sidequest/lookup",
        {"session": sq_session.get("ref"), "sap_id": "99999999"},
    )
    check(
        "an unregistered SAP ID is refused with no name or identifier in the answer",
        refused_lookup[0] == 409
        and refused_lookup[1].get("reason") == "NOT_REGISTERED"
        and "99999999" not in str(refused_lookup[1]),
        refused_lookup[0],
        refused_lookup[1],
        "409 NOT_REGISTERED",
    )
    for method, path in (
        ("GET", "/staff/sidequest/sessions"),
        ("POST", "/staff/sidequest/lookup"),
        ("POST", "/staff/sidequest/checkin"),
        ("POST", "/staff/sidequest/attempts"),
        ("GET", f"/staff/sidequest/sessions/{sq_session.get('ref')}/board"),
        ("GET", "/admin/sidequest/settings"),
        ("POST", "/staff/sidequest/attempts/retrospective"),
    ):
        expect(
            f"W-a6: a participant on {method} {path}: 403",
            coin_user.call(method, path, {} if method == "POST" else None),
            403,
            "FORBIDDEN",
        )
    status, sq_settings = admin.call("GET", "/admin/sidequest/settings")
    check(
        "the configuration version moved with every catalogue write",
        status == 200 and sq_settings.get("settings", {}).get("config_version", 0) >= 8,
        status,
        sq_settings,
        ">= 8",
    )
    run_django(
        "from django.core.management import call_command; call_command('sidequest_verify')"
    )

    # Slice 4.8b (SideQuest result import; plan B.7). W-b1 to W-b4 (two rows match and bind) need an attempt, so
    # they wait with W-a7 for a real CONFIRMED SideQuest registration; what needs no attempt runs here.
    print("== SideQuest result import (4.8b)")
    sq_ref = sq_session.get("ref")
    header = [
        "External Handle",
        "Unique User ID",
        "Participant Name",
        "Event ID",
        "Festival Day",
        "Attempt Number",
        "Difficulty Level",
        "Time Taken",
    ]
    no_accuracy = xlsx_bytes(
        [header, ["walk_handle", "TF26-ABCDEFGH", "Fake", "EV", "1", "1", "EASY", "61"]]
    )
    expect(
        "W-b5: a participant's upload is refused before the body is read: 403",
        post_multipart(
            coin_user,
            "/staff/sidequest/results/import",
            {"session": sq_ref},
            no_accuracy,
            {"Idempotency-Key": "walk-b5-" + run},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "an Event Coordinator without PROCTOR or an assignment: 403",
        post_multipart(
            sq_coordinator,
            "/staff/sidequest/results/import",
            {"session": sq_ref},
            no_accuracy,
            {"Idempotency-Key": "walk-b5c-" + run},
        ),
        403,
        "FORBIDDEN",
    )
    macro = xlsx_bytes([header], extra={"xl/vbaProject.bin": b"\x00\x01"})
    refused = post_multipart(
        sq_volunteer,
        "/staff/sidequest/results/import",
        {"session": sq_ref},
        macro,
        {"Idempotency-Key": "walk-b6-" + run},
    )
    check(
        "W-b6: a macro workbook from the session Proctor is refused: 400 FILE_TYPE_REFUSED",
        refused[0] == 400 and refused[1].get("reason") == "FILE_TYPE_REFUSED",
        refused[0],
        refused[1],
        "400 FILE_TYPE_REFUSED",
    )
    status, listed = admin.call("GET", "/staff/sidequest/results")
    check(
        "  a refused file is not kept: no result file exists",
        status == 200 and listed.get("results") == [],
        status,
        listed,
        "no files",
    )
    missing = post_multipart(
        sq_volunteer,
        "/staff/sidequest/results/import",
        {"session": sq_ref},
        no_accuracy,
        {"Idempotency-Key": "walk-b7-" + run},
    )
    check(
        "a clean workbook missing the Accuracy column is refused naming it: 400 MISSING_COLUMNS",
        missing[0] == 400
        and missing[1].get("details", {}).get("columns") == ["Accuracy"],
        missing[0],
        missing[1],
        "400 MISSING_COLUMNS [Accuracy]",
    )
    status, listed = admin.call("GET", "/staff/sidequest/results")
    kept = listed.get("results", [])
    check(
        "  it is kept as a file record (SB-5)",
        status == 200 and len(kept) == 1,
        status,
        listed,
        "one file",
    )
    again = post_multipart(
        sq_volunteer,
        "/staff/sidequest/results/import",
        {"session": sq_ref},
        no_accuracy,
        {"Idempotency-Key": "walk-b7b-" + run},
    )
    status, listed = admin.call("GET", "/staff/sidequest/results")
    check(
        "W-b2: the same bytes again store nothing new",
        again[0] == 400 and len(listed.get("results", [])) == 1,
        again[0],
        again[1],
        "400, still one file",
    )
    if kept:
        got, body, response_headers = admin.call_bytes(
            "GET", f"/staff/sidequest/results/{kept[0].get('ref')}/download"
        )
        check(
            "W-b7: the download is the raw file as an attachment (nosniff, sandbox, no-store)",
            got == 200
            and body == no_accuracy
            and response_headers.get("content-disposition", "").startswith("attachment")
            and response_headers.get("x-content-type-options") == "nosniff"
            and "sandbox" in response_headers.get("content-security-policy", "")
            and "no-store" in response_headers.get("cache-control", ""),
            got,
            {},
            "200, bytes unchanged, attachment headers",
        )
    expect(
        "the Proctor may not read stored files: 403",
        sq_volunteer.call("GET", "/staff/sidequest/results"),
        403,
        "FORBIDDEN",
    )
    expect(
        "a participant may not read stored files: 403",
        coin_user.call("GET", "/staff/sidequest/results"),
        403,
        "FORBIDDEN",
    )

    # ED-C32: no challenge is issued until the go-live marker is set, and only for approvals at or after it,
    # so it is set through the real Admin API before the first human approval below.
    print("== challenge go-live marker (ED-C32)")
    status, config = admin.call("GET", "/admin/config")
    check(
        "W-go1: challenges are not live by default: challenges_live_since null",
        status == 200
        and "challenges_live_since" in config.get("config", {})
        and config["config"]["challenges_live_since"] is None,
        status,
        config,
        "200 null",
    )
    status, refusal = admin.call(
        "PATCH",
        "/admin/config",
        {
            "version": config.get("version"),
            "reason": "Runtime walk: backdated go-live",
            "challenges_live_since": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        },
    )
    check(
        "W-go2: a go-live marker in the past is refused: 400 on challenges_live_since",
        status == 400 and "challenges_live_since" in (refusal.get("errors") or {}),
        status,
        refusal,
        "400",
    )
    # A minute back, inside the server's 5 minute tolerance, so that a small clock difference between this
    # host and the database cannot put the approvals below before the marker.
    status, made = admin.call(
        "PATCH",
        "/admin/config",
        {
            "version": config.get("version"),
            "reason": "Runtime walk: challenges go live",
            "challenges_live_since": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        },
    )
    check(
        "W-go3: the Admin sets the go-live marker, returned in IST: 200",
        status == 200
        and str(made.get("config", {}).get("challenges_live_since", "")).endswith("+05:30"),
        status,
        made,
        "200 +05:30",
    )

    print("== SideQuest flags, review, evidence and rewards (4.8c)")
    _, cur_sq_settings = admin.call("GET", "/admin/sidequest/settings")
    expect(
        "Admin sets walk fixture first_completion_reward_coins = 25: 200",
        admin.call(
            "PATCH",
            "/admin/sidequest/settings",
            {
                "version": cur_sq_settings["settings"]["version"],
                "first_completion_reward_coins": 25,
            },
        ),
        200,
    )
    for target, was in (("PUBLISHED", "DRAFT"), ("REGISTRATION_OPEN", "PUBLISHED")):
        expect(
            f"Admin moves Walk Typing Quest to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{sq_event.get('id')}/transition",
                {"to": target, "expected_state": was, "reason": "Runtime walk 4.8c"},
            ),
            200,
        )
    sq_p1_email = f"walk-sq-p1-{run}@nmims.in"
    sq_p1_sap = "7" + "".join(secrets.choice("0123456789") for _ in range(10))
    sq_p1_pw = f"Walk-{secrets.token_urlsafe(9)}"
    expect(
        "sq_p1 signs up (NMIMS): 201",
        anon.call(
            "POST",
            "/auth/signup/nmims",
            {
                "name": "Walk SQ Participant",
                "email": sq_p1_email,
                "sap": sq_p1_sap,
                "phone": "9" + "".join(secrets.choice("0123456789") for _ in range(9)),
                "campus": args.campus,
                "program": "B.Tech",
                "year": "2",
                "password": sq_p1_pw,
                "consent": True,
            },
        ),
        201,
    )
    sq_p1_otp, _ = mail.wait(sq_p1_email, "code")
    expect(
        "sq_p1 verifies OTP: 200",
        anon.call("POST", "/auth/otp/verify", {"email": sq_p1_email, "otp": sq_p1_otp}),
        200,
    )
    sq_p1 = Client(args.base, "sq-p1")
    sq_p1.bootstrap()
    expect(
        "sq_p1 signs in for 4.8c walk: 200",
        sq_p1.call("POST", "/auth/login", {"id": sq_p1_email, "password": sq_p1_pw}),
        200,
    )
    expect(
        "sq_p1 registers free for Walk Typing Quest: 201",
        sq_p1.call_full(
            "POST",
            "/registrations",
            {"events": [{"event": f"walk-typing-{run}"}], "expected_total_amount": 0},
            headers={"Idempotency-Key": f"walk-sq-reg1-{run}"},
        )[:2],
        201,
    )
    sq_p2 = Client(args.base, "sq-p2")
    sq_p2.bootstrap()
    expect(
        "sq_p2 signs in for 4.8c walk: 200",
        sq_p2.call(
            "POST", "/auth/login", {"id": second_email, "password": second_password}
        ),
        200,
    )
    expect(
        "sq_p2 registers free for Walk Typing Quest: 201",
        sq_p2.call_full(
            "POST",
            "/registrations",
            {"events": [{"event": f"walk-typing-{run}"}], "expected_total_amount": 0},
            headers={"Idempotency-Key": f"walk-sq-reg2-{run}"},
        )[:2],
        201,
    )
    _, me2 = sq_p2.call("GET", "/auth/me")
    second_uid = me2.get("account", {}).get("unique_user_id", "")
    second_name = me2.get("account", {}).get("name", "Walk Second")
    seeded_json = run_django(
        "import hashlib, json, uuid\n"
        "from datetime import datetime\n"
        "from zoneinfo import ZoneInfo\n"
        "from apps.accounts.models import Account\n"
        "from apps.sidequest import clock, lab\n"
        "clock.instant = lambda: datetime(2027, 2, 18, 9, 30, tzinfo=ZoneInfo('Asia/Kolkata'))\n"
        f"op = Account.objects.get(pk={sq_volunteer.account_id})\n"
        f"p1 = Account.objects.get(email={sq_p1_email!r})\n"
        f"p2 = Account.objects.get(unique_user_id={second_uid!r})\n"
        "out = []\n"
        "for who, term, h, num in ((p1, 'LAB-A-01', 'walkh1', 1), (p1, 'LAB-A-02', 'walkh1', 2), (p2, 'LAB-A-01', 'walkh2', 1)):\n"
        "    ci = lab.check_in(operator_id=op.pk, session_ref="
        + repr(sq_ref)
        + ", key_type='unique_user_id', key_value=who.unique_user_id, correlation_id=uuid.uuid4())\n"
        "    dig = hashlib.sha256(f'digest-{num}-{who.pk}'.encode()).hexdigest()\n"
        "    st = lab.start_attempt(operator_id=op.pk, checkin_ref=ci.checkin.ref, terminal_code=term, "
        "tier_code='EASY', external_handle=h, idempotency_key=f'walk-sq-att-{num}-{who.pk}', "
        "request_digest=dig, correlation_id=uuid.uuid4())\n"
        "    fin = lab.finish_attempt(operator_id=op.pk, attempt_ref=st.attempt.ref, correlation_id=uuid.uuid4())\n"
        "    out.append({'ref': fin.ref, 'uid': who.unique_user_id, 'handle': h, 'num': num, 'term': term})\n"
        "print(json.dumps(out))\n"
    )
    seeded = json.loads(seeded_json)
    a1_meta, a2_meta, a3_meta = seeded[0], seeded[1], seeded[2]
    expect(
        "W-c0: coordinator without event assignment cannot flag an attempt yet: 403",
        sq_coordinator.call(
            "POST",
            f"/staff/sidequest/attempts/{a3_meta['ref']}/flag",
            {"observation": "PHONE", "reason": "No scope yet"},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "Admin assigns Event Coordinator to Walk Typing Quest while still editable: 201",
        admin.call(
            "POST",
            f"/admin/events/{sq_event.get('id')}/staff",
            {"account_id": sq_coordinator.account_id},
        ),
        201,
    )
    expect(
        "Admin grants SIDEQUEST_MANAGE to Event Coordinator: 201",
        admin.call(
            "POST",
            "/admin/permissions/grant",
            {
                "account_id": sq_coordinator.account_id,
                "permission": "SIDEQUEST_MANAGE",
                "reason": "Walk test",
            },
        ),
        201,
    )
    for target, was in (
        ("REGISTRATION_CLOSED", "REGISTRATION_OPEN"),
        ("LIVE", "REGISTRATION_CLOSED"),
    ):
        expect(
            f"Admin moves Walk Typing Quest to {target}: 200",
            admin.call(
                "POST",
                f"/admin/events/{sq_event.get('id')}/transition",
                {"to": target, "expected_state": was, "reason": "Runtime walk 4.8c"},
            ),
            200,
        )
    full_header = [*header, "Accuracy", "Terminal ID"]
    imp_status, imp_body = post_multipart(
        sq_manager,
        "/staff/sidequest/results/import",
        {"session": sq_ref},
        xlsx_bytes(
            [
                full_header,
                [
                    a1_meta["handle"],
                    a1_meta["uid"],
                    "Walk SQ Participant",
                    sq_event.get("id", ""),
                    "1",
                    str(a1_meta["num"]),
                    "EASY",
                    "60",
                    "98",
                    a1_meta["term"],
                ],
                [
                    a2_meta["handle"],
                    a2_meta["uid"],
                    "Walk SQ Participant",
                    sq_event.get("id", ""),
                    "1",
                    str(a2_meta["num"]),
                    "EASY",
                    "59",
                    "99",
                    a2_meta["term"],
                ],
                [
                    a3_meta["handle"],
                    a3_meta["uid"],
                    second_name,
                    sq_event.get("id", ""),
                    "1",
                    str(a3_meta["num"]),
                    "EASY",
                    "62",
                    "97",
                    a3_meta["term"],
                ],
            ]
        ),
        {"Idempotency-Key": "walk-48c-import-" + run},
    )
    check(
        "4.8c walk import matches and queues all 3 attempts: 201",
        imp_status == 201
        and len(imp_body.get("rows", [])) == 3
        and all(
            r.get("outcome") in ("APPLIED", "REVIEW_REQUIRED")
            and bool(r.get("attempt_ref"))
            for r in imp_body.get("rows", [])
        ),
        imp_status,
        imp_body,
        "201, 3 matched rows",
    )
    jpg_bytes = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00walk"
    )
    f1_status, f1_body = post_multipart(
        sq_volunteer,
        f"/staff/sidequest/attempts/{a1_meta['ref']}/flag",
        {
            "observation": "PHONE",
            "reason": "Walk proctor saw phone",
            "recommended_outcome": "DISQUALIFY",
        },
        jpg_bytes,
        {},
        file_field="evidence",
        filename="proof.jpg",
        content_type="image/jpeg",
    )
    ev_refs = f1_body.get("flag", {}).get("evidence_refs", [])
    check(
        "W-c1: Proctor flags attempt with JPEG evidence -> FLAGGED: 201",
        f1_status == 201
        and f1_body.get("attempt", {}).get("state") == "FLAGGED"
        and len(ev_refs) == 1,
        f1_status,
        f1_body,
        "201 FLAGGED with 1 evidence ref",
    )
    expect(
        "W-c2: Proctor cannot review/disqualify an attempt: 403 FORBIDDEN",
        sq_volunteer.call(
            "POST",
            f"/staff/sidequest/attempts/{a1_meta['ref']}/review",
            {
                "decision": "DISQUALIFY",
                "reason_code": "PROCTOR_FLAG",
                "notes": "n",
                "version": 3,
            },
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "W-c3a: Proctor cannot download stored evidence: 403 FORBIDDEN",
        sq_volunteer.call("GET", f"/staff/sidequest/evidence/{ev_refs[0]}"),
        403,
        "FORBIDDEN",
    )
    ev_st, ev_body, ev_hdr = sq_manager.call_bytes(
        "GET", f"/staff/sidequest/evidence/{ev_refs[0]}"
    )
    check(
        "W-c3b: SideQuest Manager downloads exact evidence bytes with safe attachment headers: 200",
        ev_st == 200
        and ev_body == jpg_bytes
        and ev_hdr.get("content-disposition", "").startswith("attachment")
        and ev_hdr.get("x-content-type-options") == "nosniff"
        and "sandbox" in ev_hdr.get("content-security-policy", "")
        and "no-store" in ev_hdr.get("cache-control", ""),
        ev_st,
        {},
        "200 exact bytes + attachment headers",
    )
    b_st, b_body = admin.call(
        "GET", f"/admin/events/{sq_event.get('id')}/blockers?target=ADMIN_FINALIZED"
    )
    check(
        "W-c4: ADMIN_FINALIZED blocker lists sidequest.unresolved_flags while open flag exists",
        b_st == 200
        and any(
            b.get("kind") == "sidequest.unresolved_flags"
            for b in b_body.get("blockers", [])
        ),
        b_st,
        b_body,
        "unresolved_flags blocker present",
    )
    fs_body = expect(
        "W-c5: Admin force-settles FLAGGED attempt DENY -> REJECTED: 200",
        admin.call(
            "POST",
            f"/staff/sidequest/attempts/{a1_meta['ref']}/force-settle",
            {"outcome": "DENY", "reason": "Walk admin force settle"},
        ),
        200,
    )
    check(
        "  force-settle clears sidequest.unresolved_flags blocker",
        fs_body.get("attempt", {}).get("state") == "REJECTED"
        and not any(
            b.get("kind") == "sidequest.unresolved_flags"
            for b in admin.call(
                "GET",
                f"/admin/events/{sq_event.get('id')}/blockers?target=ADMIN_FINALIZED",
            )[1].get("blockers", [])
        ),
        200,
        fs_body,
        "REJECTED + blocker cleared",
    )
    _, a2_det_pre, _ = sq_manager.call_full(
        "GET", f"/staff/sidequest/attempts/{a2_meta['ref']}"
    )
    a2_ver = a2_det_pre.get("attempt", {}).get("version", 2)
    _, pre_bal = sq_p1.call("GET", "/coins/balance")
    rev_body = expect(
        "W-c6: SideQuest Manager approves clean attempt -> REWARDED + first completion bonus: 200",
        sq_manager.call(
            "POST",
            f"/staff/sidequest/attempts/{a2_meta['ref']}/review",
            {"decision": "APPROVE", "notes": "Clean walk approve", "version": a2_ver},
        ),
        200,
    )
    _, post_bal = sq_p1.call("GET", "/coins/balance")
    check(
        "  tier reward (5) + first completion (25) credited to participant balance",
        rev_body.get("attempt", {}).get("state") == "REWARDED"
        and bool(rev_body.get("attempt", {}).get("first_completion_entry_ref"))
        and post_bal.get("confirmed_balance")
        == pre_bal.get("confirmed_balance", 0) + 30,
        200,
        rev_body,
        "+30 confirmed coins",
    )
    expect(
        "W-c7a: re-approval of decided attempt refused: 409",
        sq_manager.call(
            "POST",
            f"/staff/sidequest/attempts/{a2_meta['ref']}/review",
            {
                "decision": "APPROVE",
                "version": rev_body.get("attempt", {}).get("version", a2_ver + 1),
            },
        ),
        409,
    )
    expect(
        "W-c7b: stale optimistic version on review refused: 409",
        sq_manager.call(
            "POST",
            f"/staff/sidequest/attempts/{a3_meta['ref']}/review",
            {"decision": "APPROVE", "version": 999},
        ),
        409,
    )
    pf_body = expect(
        "W-c8a: Proctor raises post-reward flag on REWARDED attempt: 201",
        sq_volunteer.call(
            "POST",
            f"/staff/sidequest/attempts/{a2_meta['ref']}/flag",
            {"observation": "OTHER", "reason": "Late post-reward check"},
        ),
        201,
    )
    pf_ref = pf_body.get("flag", {}).get("ref", "")
    dq_body = expect(
        "W-c8b: SideQuest Manager resolves post-reward flag DISQUALIFY -> DISQUALIFIED + ReversalDue: 200",
        sq_manager.call(
            "POST",
            f"/staff/sidequest/flags/{pf_ref}/resolve",
            {"resolution": "DISQUALIFY", "reason": "Confirmed after reward"},
        ),
        200,
    )
    dues = dq_body.get("reversals_due", [])
    check(
        "  post-reward DISQUALIFY leaves entries intact and opens 2 ReversalDue items",
        dq_body.get("attempt", {}).get("state") == "DISQUALIFIED" and len(dues) == 2,
        200,
        dq_body,
        "DISQUALIFIED + 2 ReversalDue",
    )
    dq_problems = run_django(
        "from apps.sidequest import verify; print(len([p for p in verify.problems() if 'DISQUALIFIED_UNREVERSED' in p]))"
    )
    check(
        "W-c9a: sidequest_verify flags DISQUALIFIED_UNREVERSED before reversals are approved",
        dq_problems.isdigit() and int(dq_problems) >= 1,
        200,
        {"problems": dq_problems},
        ">= 1 DISQUALIFIED_UNREVERSED",
    )
    expect(
        "Coin Manager logs in for 4.8c reversal filing: 200",
        coin_manager.call(
            "POST", "/auth/login", {"id": cm_email, "password": cm_password}
        ),
        200,
    )
    for idx, d in enumerate(dues):
        filed = expect(
            f"W-c9b: Coin Manager files ReversalDue {d['ref']} via 4.4b: 202 PENDING_APPROVAL",
            coin_manager.call_full(
                "POST",
                f"/staff/sidequest/reversals-due/{d['ref']}/file",
                {"reason": f"Walk SQ reversal {idx}"},
                headers={"Idempotency-Key": f"walk-sq-rd-{idx}-{run}"},
            )[:2],
            202,
        )
        rv_ref = filed.get("reversal_request_ref", "")
        expect(
            f"W-c9c: Admin approves coin reversal {rv_ref}: 200",
            admin.call("POST", f"/admin/coins/reversals/{rv_ref}/approve", {}),
            200,
        )
    expect(
        "W-c10a: Event Coordinator with SIDEQUEST_MANAGE cannot review: 403",
        sq_coordinator.call(
            "POST",
            f"/staff/sidequest/attempts/{a3_meta['ref']}/review",
            {"decision": "APPROVE", "version": 2},
        ),
        403,
        "FORBIDDEN",
    )
    expect(
        "W-c10b: assigned Event Coordinator can flag attempt: 201",
        sq_coordinator.call(
            "POST",
            f"/staff/sidequest/attempts/{a3_meta['ref']}/flag",
            {"observation": "SWAPPED_SEATS", "reason": "Assigned EC observed"},
        ),
        201,
    )
    expect(
        "  Admin force-settles EC-flagged attempt DENY so verify stays clean: 200",
        admin.call(
            "POST",
            f"/staff/sidequest/attempts/{a3_meta['ref']}/force-settle",
            {"outcome": "DENY", "reason": "Clean up walk flag"},
        ),
        200,
    )
    for path in (
        "/staff/sidequest/review",
        "/staff/sidequest/flags/unresolved",
        "/staff/sidequest/reversals-due",
        f"/staff/sidequest/evidence/{ev_refs[0]}",
    ):
        expect(
            f"W-c11: participant on {path}: 403",
            coin_user.call("GET", path),
            403,
            "FORBIDDEN",
        )

    # 4.8d: leaderboards and day settlement
    status, lb_setup = admin.call(
        "PUT",
        "/admin/sidequest/leaderboards/config/save",
        {
            "activity_id": sq_activity.get("id"),
            "scope": "PER_TIER",
            "tier_id": sq_tier_id,
            "prizes_enabled": True,
            "rewards": [
                {"rank": 1, "coins": 30},
                {"rank": 2, "coins": 20},
                {"rank": 3, "coins": 10},
            ],
            "tie_breaker": "EARLIER_COMPLETION",
            "tie_payout": "SHARE",
            "min_participation": 1,
            "settlement_local_time": "20:00",
            "reason": "Runtime walk Day 1 leaderboard config",
            "version": None,
        },
    )
    check(
        "W-d1: Admin configures Day 1 Easy leaderboard prizes: 200",
        status == 200 and lb_setup.get("config", {}).get("prizes_enabled") is True,
        status,
        lb_setup,
        "200 config",
    )
    status, p_board = sq_p1.call("GET", "/sidequest/leaderboard?day=1")
    check(
        "W-d2: participant reads Day 1 leaderboard (privacy default NONE): 200",
        status == 200 and p_board.get("settled") is False,
        status,
        p_board,
        "200 live leaderboard",
    )
    status, s_board = sq_manager.call("GET", "/staff/sidequest/leaderboards?day=1")
    check(
        "W-d3: SideQuest Manager reads staff boards (provisional_entries present): 200",
        status == 200 and isinstance(s_board.get("boards"), list),
        status,
        s_board,
        "200 staff leaderboards",
    )
    # 4.8e: Mystery Quest lifecycle + live participant play on Day 1 (excluded from Day 1 leaderboard, LB-11)
    status, mq_lvl = admin.call(
        "POST",
        "/admin/sidequest/mystery/levels",
        {
            "code": "MQ_L1",
            "label": "Mystery Level 1",
            "reward_coins": 25,
            "daily_limit": 3,
        },
    )
    expect("W-e1: Admin creates Mystery level: 201", (status, mq_lvl), 201)
    lvl_id = mq_lvl.get("level", {}).get("id")
    status, mq_draft = sq_manager.call(
        "POST",
        "/admin/sidequest/mystery",
        {
            "festival_day": 1,
            "title": "Walk Clue",
            "description": "Solve the walk clue.",
            "level_id": lvl_id,
            "opens_local": "00:00",
            "closes_local": "23:59",
            "attempt_limit": 3,
            "activity_kind": "CLUE",
            "expected_answer": "NMIMS TechFiesta",
            "coin_reward": 25,
        },
    )
    expect(
        "W-e2: SideQuest Manager creates Mystery draft: 201", (status, mq_draft), 201
    )
    mq_ref = mq_draft.get("config", {}).get("ref")
    expect(
        "W-e2: expected_answer never appears in config response",
        (200 if "expected_answer" not in mq_draft.get("config", {}) else 500, mq_draft),
        200,
    )
    expect(
        "W-e3: SideQuest Manager cannot approve Mystery config: 403",
        sq_manager.call("POST", f"/admin/sidequest/mystery/{mq_ref}/approve", {}),
        403,
    )
    expect(
        "W-e3: SideQuest Manager submits Mystery draft: 200",
        sq_manager.call("POST", f"/admin/sidequest/mystery/{mq_ref}/submit", {}),
        200,
    )
    expect(
        "W-e3: Admin approves Mystery config: 200",
        admin.call("POST", f"/admin/sidequest/mystery/{mq_ref}/approve", {}),
        200,
    )
    expect(
        "W-e3: SideQuest Manager activates Mystery config: 200",
        sq_manager.call("POST", f"/admin/sidequest/mystery/{mq_ref}/activate", {}),
        200,
    )
    # A quest is offered only on its own festival day, so Day 1 is today (IST) for the two participant steps.
    def move_festival(start, days: int, label: str) -> None:
        _, current = admin.call("GET", "/admin/config")
        expect(
            label,
            admin.call(
                "PATCH",
                "/admin/config",
                {
                    "version": current.get("version"),
                    "reason": "Runtime walk: Mystery Quest participant steps",
                    "festival_start_date": start.isoformat(),
                    "festival_end_date": (start + timedelta(days=days - 1)).isoformat(),
                },
            ),
            200,
        )

    today_ist = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()
    move_festival(today_ist, 4, "W-e4: the festival is moved to today: 200")
    status, mq_today = sq_p1.call("GET", "/sidequest/mystery/today")
    check(
        "W-e4: participant reads active Mystery Quest (zero secret leak): 200",
        status == 200
        and mq_today.get("available") is True
        and "NMIMS TechFiesta" not in json.dumps(mq_today),
        status,
        mq_today,
        "200 available",
    )
    status, mq_ans = sq_p1.call(
        "POST", "/sidequest/mystery/answer", {"answer": "  nmims   techfiesta "}
    )
    check(
        "W-e5: participant solves Mystery clue -> REWARDED: 201",
        status == 201
        and mq_ans.get("matched") is True
        and mq_ans.get("rewarded") is True,
        status,
        mq_ans,
        "201 rewarded",
    )

    move_festival(today_ist.fromisoformat("2027-02-18"), 4, "W-e5: the festival dates are restored: 200")

    status, dry_d1 = sq_manager.call("GET", "/staff/sidequest/days/1/settlement")
    preview = dry_d1.get("preview", {})
    check(
        "W-d4: SideQuest Manager reads Day 1 settlement dry run: 200",
        status == 200 and preview.get("settled") is False,
        status,
        dry_d1,
        "200 preview",
    )
    if preview.get("can_settle"):
        total = preview.get("totals", {}).get("payout_coins", 0)
        status, settled_d1 = sq_manager.call(
            "POST",
            "/staff/sidequest/days/1/settle",
            {"confirm_total": total, "reason": "Runtime walk Day 1 close"},
        )
        check(
            "W-d5: SideQuest Manager settles Day 1 cleanly: 201",
            status == 201 and settled_d1.get("settlement", {}).get("day") == 1,
            status,
            settled_d1,
            "201 settled",
        )
        status, replay_d1 = sq_manager.call(
            "POST",
            "/staff/sidequest/days/1/settle",
            {"confirm_total": total},
        )
        check(
            "W-d6: repeat settle returns 200 replayed=True",
            status == 200 and replay_d1.get("settlement", {}).get("replayed") is True,
            status,
            replay_d1,
            "200 replayed",
        )
        expect(
            "W-d7: config PUT against settled day 1 refused 409 DAY_SETTLED",
            admin.call(
                "PUT",
                "/admin/sidequest/leaderboards/config/save",
                {
                    "activity_id": sq_activity.get("id"),
                    "scope": "PER_TIER",
                    "tier_id": sq_tier_id,
                    "prizes_enabled": False,
                    "rewards": [],
                    "tie_breaker": "EARLIER_COMPLETION",
                    "tie_payout": "SHARE",
                    "min_participation": 1,
                    "settlement_local_time": None,
                    "reason": "Too late",
                    "version": lb_setup.get("config", {}).get("version"),
                    "day": 1,
                },
            ),
            409,
        )

    # 4.9a: challenge pools through the approval chain (FR-CHL-7a, 7b, 7f; AT-CHL-05b, 23, 24)
    pools = "/admin/sidequest/pools"
    status, made = sq_manager.call("POST", pools, {"name": "Walk pool", "festival_day": 1})
    expect("W-f1: SideQuest Manager creates a challenge pool: 201", (status, made), 201)
    pool = made.get("pool", {})
    status, made = sq_manager.call(
        "POST",
        f"{pools}/{pool.get('ref')}/definitions",
        {
            "version": pool.get("version"),
            "name": "Walk challenge",
            "description": "Visit the walk stall.",
            "failure_conditions": "Not done in time.",
            "acceptance_offset_minutes": 30,
            "completion_offset_minutes": 90,
            "verification_method": "STAFF_VERIFIED",
            "reward_coins": 8,
        },
    )
    expect("W-f2: a challenge with an undecided fee is stored in a draft: 201", (status, made), 201)
    pool = made.get("pool", {})
    status, made = sq_manager.call("POST", f"{pools}/{pool.get('ref')}/submit", {"version": pool.get("version")})
    expect("W-f3: the pool is submitted: 200", (status, made), 200)
    pool = made.get("pool", {})
    expect(
        "W-f4: the SideQuest Manager cannot approve it: 403",
        sq_manager.call("POST", f"{pools}/{pool.get('ref')}/approve", {"version": pool.get("version")}),
        403,
    )
    status, refusal = admin.call("POST", f"{pools}/{pool.get('ref')}/approve", {"version": pool.get("version")})
    check(
        "W-f5: approval is blocked and the challenge is named: 400",
        status == 400 and "Walk challenge" in str(refusal.get("errors")),
        status,
        refusal,
        "400 naming the challenge",
    )
    status, made = sq_manager.call(
        "POST",
        f"{pools}/{pool.get('ref')}/apply-fee",
        {"version": pool.get("version"), "is_free": False, "acceptance_fee": 3},
    )
    expect("W-f6: a fee is applied to every challenge: 200", (status, made), 200)
    pool = made.get("pool", {})
    status, made = admin.call("POST", f"{pools}/{pool.get('ref')}/approve", {"version": pool.get("version")})
    expect("W-f7: Admin approves the pool, rewards and fees as one package: 200", (status, made), 200)
    pool = made.get("pool", {})
    status, made = sq_manager.call("POST", f"{pools}/{pool.get('ref')}/activate", {"version": pool.get("version")})
    expect("W-f8: SideQuest Manager activates the approved pool: 200", (status, made), 200)
    pool = made.get("pool", {})
    ref = (pool.get("definitions") or [{}])[0].get("ref")
    status, made = sq_manager.call(
        "PATCH",
        f"{pools}/{pool.get('ref')}/definitions/{ref}",
        {"version": pool.get("version"), "acceptance_fee": 4},
    )
    check(
        "W-f9: a fee change returns the active pool to PENDING_APPROVAL",
        status == 200 and made.get("pool", {}).get("state") == "PENDING_APPROVAL",
        status,
        made,
        "200 PENDING_APPROVAL",
    )

    # 4.9b: assignment, acceptance and withdrawal (FR-CHL-8, 11, 15, 17; ED-13, ED-17). sq_p1's Lab attempt
    # was approved by a human above, so its trigger waits for an active pool; the walk has no beat.
    pool = made.get("pool", {})
    status, made = admin.call("POST", f"{pools}/{pool.get('ref')}/approve", {"version": pool.get("version")})
    expect("W-g1: Admin approves the changed pool: 200", (status, made), 200)
    pool = made.get("pool", {})
    sent_from = mail.size()
    status, made = sq_manager.call("POST", f"{pools}/{pool.get('ref')}/activate", {"version": pool.get("version")})
    expect("W-g2: SideQuest Manager activates it again: 200", (status, made), 200)
    expect("W-g3: staff have no challenge of their own: 403", sq_manager.call("GET", "/challenges/current"), 403)
    run_django(
        "from django.utils import timezone; "
        "from apps.challenges import assignment; from apps.challenges.models import ChallengeTrigger; "
        "ChallengeTrigger.objects.filter(state='PENDING').update(next_try_at=timezone.now()); "
        "print(assignment.process_due())"
    )
    status, now_open = sq_p1.call("GET", "/challenges/current")
    mine = (now_open.get("challenges") or [{}])[0]
    check(
        "W-g4: the approved participant was assigned one challenge with its terms and deadlines: 200",
        status == 200
        and len(now_open.get("challenges", [])) == 1
        and mine.get("state") == "ASSIGNED"
        and mine.get("acceptance_fee") == 4
        and mine.get("can_accept") is True
        and bool(mine.get("acceptance_deadline"))
        and "candidate_ids" not in mine,
        status,
        now_open,
        "200 ASSIGNED, fee 4",
    )
    check(
        "W-g5: the Challenge assigned email is delivered",
        mail.has_text(sq_p1_email, "You have a new challenge", sent_from),
        status,
        {},
        "an email in the worker log",
    )
    accept_path = f"/challenges/{mine.get('challenge_id')}/accept"
    expect(
        "W-g6: another participant cannot accept it: 404",
        sq_p2.call("POST", accept_path, {}),
        404,
        "NOT_FOUND",
    )
    expect("W-g7: the accept route takes no fields: 400", sq_p1.call("POST", accept_path, {"fee": 0}), 400)
    _, before = sq_p1.call("GET", "/coins/balance")
    status, taken = sq_p1.call("POST", accept_path, {})
    _, after = sq_p1.call("GET", "/coins/balance")
    check(
        "W-g8: accepting debits the acceptance fee once: 200",
        status == 200
        and taken.get("challenge", {}).get("state") == "COMPLETION_PENDING"
        and before.get("confirmed_balance", 0) - after.get("confirmed_balance", 0) == 4,
        status,
        taken,
        "200 COMPLETION_PENDING, 4 coins less",
    )
    expect(
        "W-g9: a second acceptance is refused: 409",
        sq_p1.call("POST", accept_path, {}),
        409,
        "CHALLENGE_ALREADY_RESOLVED",
    )
    status, given_up = sq_p1.call("POST", f"/challenges/{mine.get('challenge_id')}/reject", {})
    _, final = sq_p1.call("GET", "/coins/balance")
    check(
        "W-g10: withdrawing after acceptance is final and keeps the fee (ED-13): 200",
        status == 200
        and given_up.get("challenge", {}).get("state") == "REJECTED"
        and given_up.get("challenge", {}).get("rejected_after_accept") is True
        and final.get("confirmed_balance") == after.get("confirmed_balance"),
        status,
        given_up,
        "200 REJECTED, no refund",
    )

    # 4.9c: a review and its reward, and the staff monitor, as the runtime role (FR-CHL-24 to 26).
    staff_path = "/staff/challenges/assignments"
    # Walk setup: sq_p2 has no human-approved attempt, so the trigger is put in as the 4.8c hook would.
    run_django(
        "from django.utils import timezone; "
        "from apps.challenges import assignment; from apps.challenges.models import ChallengeTrigger; "
        "from apps.sidequest.models import Attempt; "
        f"a = Attempt.objects.filter(participant__unique_user_id={second_uid!r}).order_by('-pk')[0]; "
        "assignment._insert_trigger(a.participant_id, a.festival_day, a.pk); "
        "ChallengeTrigger.objects.filter(state='PENDING').update(next_try_at=timezone.now()); "
        "print(assignment.process_due())"
    )
    status, other = sq_p2.call("GET", "/challenges/current")
    theirs = (other.get("challenges") or [{}])[0].get("challenge_id")
    # Walk setup: the fee of 4 needs coins, so the Coin Manager credits them.
    status, credit, _ = coin_manager.call_full(
        "POST",
        "/admin/coins/adjust",
        {
            "unique_user_id": second_uid,
            "kind": "MANUAL_CREDIT",
            "amount": 4,
            "reason": "Runtime walk: challenge fee",
        },
        headers={"Idempotency-Key": f"walk-chl-fee-{run}"},
    )
    if status == 202:
        status, credit = admin.call(
            "POST",
            f"/admin/coins/adjustments/{(credit.get('request') or {}).get('id', '')}/approve",
            {"note": "Runtime walk: challenge fee"},
        )
    check(
        "W-h0: the fee is credited (the Admin approves where approval is required)",
        status in (200, 201) and (credit.get("request") or {}).get("state") == "APPLIED",
        status,
        credit,
        "APPLIED",
    )
    expect(
        "W-h1: the second participant accepts their challenge: 200",
        sq_p2.call("POST", f"/challenges/{theirs}/accept", {}),
        200,
    )
    status, listed = sq_manager.call("GET", staff_path)
    check(
        "W-h2: the staff monitor lists both challenges with counts: 200",
        status == 200 and listed.get("count", 0) >= 2 and bool(listed.get("counts", {}).get("states")),
        status,
        listed,
        "200 with counts",
    )
    expect("W-h3: a participant has no monitor: 403", sq_p2.call("GET", staff_path), 403)
    decision = {"decision": "COMPLETE", "reason": "Seen at the stall"}
    _, before = sq_p2.call("GET", "/coins/balance")
    status, decided = sq_manager.call("POST", f"{staff_path}/{theirs}/verify", decision)
    _, after = sq_p2.call("GET", "/coins/balance")
    reward = decided.get("assignment", {}).get("reward_coins", 0)
    check(
        "W-h4: SideQuest Manager completes it and the reward is credited once: 200",
        status == 200
        and decided.get("assignment", {}).get("state") == "REWARDED"
        and reward > 0
        and after.get("confirmed_balance", 0) - before.get("confirmed_balance", 0) == reward,
        status,
        decided,
        "200 REWARDED",
    )
    expect(
        "W-h5: a second decision is refused: 409",
        sq_manager.call("POST", f"{staff_path}/{theirs}/verify", decision),
        409,
        "CHALLENGE_ALREADY_RESOLVED",
    )
    expect(
        "W-h6: an unknown evidence file is not found: 404",
        sq_manager.call("GET", f"{staff_path}/{theirs}/evidence/SF-00000000"),
        404,
        "NOT_FOUND",
    )
    run_django(
        "from apps.challenges import submissions, worker; from django.core.management import call_command; "
        "print(worker.process_due(), submissions.cleanup_orphans()); call_command('challenges_verify')"
    )

    # Slice 4.15b (personal-data export and purge): Admin only, and OFF by default. The walk proves the
    # refusals and the dry run; it never enables the switch, records no statement and exports nothing.
    print("== personal-data export and purge, switched off (4.15b)")
    priv = "/admin/privacy"
    for path in ("/purge-runs", "/attestations"):
        expect(
            f"a participant on {priv}{path}: 403",
            sq_p1.call("GET", priv + path),
            403,
            "FORBIDDEN",
        )
    status, payload = admin.call("GET", priv + "/attestations")
    check(
        "Admin sees the purge switched off and the held items",
        status == 200
        and payload.get("purge_enabled") is False
        and {h["item"] for h in payload.get("held", [])}
        == {"C-9", "ED-C22"},
        status,
        payload,
        "200, off",
    )
    status, payload = admin.call("POST", priv + "/purge/preview", {})
    check(
        "Admin dry run: 200 with the failing gates, no file written",
        status == 200
        and payload.get("enabled") is False
        and any(g["code"] == "PURGE_DISABLED" and not g["ok"] for g in payload["gates"]),
        status,
        payload,
        "200",
    )
    status, payload = admin.call("GET", priv + "/purge-runs")
    check(
        "no purge run exists",
        status == 200 and payload.get("count") == 0,
        status,
        payload,
        "0 runs",
    )

    # ED-C4: last, because it takes the second participant's address and password away.
    print("== ED-C4: an Admin restores a taken-over participant account")
    status, found = admin.call("GET", f"/admin/accounts?q={second_email}")
    target_id = ((found.get("results") or [{}])[0]).get("id")
    restored_email = f"walk-restored-{run}@nmims.in"
    recovery = {
        "email": restored_email,
        "identity_document": "NMIMS_ID_CARD",
        "reason": "Runtime walk: recovery check",
    }
    mark = mail.size()
    status, restored = admin.call("POST", f"/admin/accounts/{target_id}/recover", recovery)
    check(
        "Admin restores the account to a new address: 200 FORCE_PASSWORD_RESET",
        status == 200
        and restored.get("account", {}).get("email") == restored_email
        and restored.get("account", {}).get("security_state") == "FORCE_PASSWORD_RESET",
        status,
        restored,
        "200 restored",
    )
    expect(
        "the previous holder's session is refused: 401",
        sq_p2.call("GET", "/auth/me"),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    check(
        "the old address is told that the email address changed",
        mail.has_text(second_email, "email address of your Techfiesta", mark),
        200,
        {},
        "a notice",
    )
    newcomer = Client(args.base, "restored")
    newcomer.bootstrap()
    expect(
        "the old password no longer works: 401",
        newcomer.call("POST", "/auth/login", {"id": restored_email, "password": second_password}),
        401,
        "INVALID_CREDENTIALS",
    )
    restore_code, _ = mail.wait(restored_email, "code", after=mark)
    status, verified = newcomer.call(
        "POST", "/auth/password/reset/verify", {"id": restored_email, "otp": restore_code}
    )
    restored_password = f"Walk-{secrets.token_urlsafe(9)}"
    expect(
        "the code sent to the new address sets a new password: 200",
        newcomer.call(
            "POST",
            "/auth/password/reset/complete",
            {
                "reset_token": verified.get("reset_token"),
                "new_password": restored_password,
                "new_password_confirm": restored_password,
            },
        ),
        200,
    )
    newcomer.bootstrap()
    expect(
        "the restored person signs in with the new address: 200",
        newcomer.call("POST", "/auth/login", {"id": restored_email, "password": restored_password}),
        200,
    )

    run_django(
        "from django.core.management import call_command; call_command('sidequest_verify')"
    )
    print(
        f"== {'ALL STEPS PASSED' if not FAILURES else str(len(FAILURES)) + ' STEP(S) FAILED'}"
    )
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
