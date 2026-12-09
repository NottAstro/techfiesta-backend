# ruff: noqa: S101  (test assertions)
"""AT-CNT-04 / FR-CNT-12: email is the only outbound notification channel (4.7a plan §12).

"SMS or push notification sought: none exists." Proven four ways: no SMS, push or messaging package among
the dependencies (pyproject, the lock file, the portal's package.json), no import of such an SDK in the
backend, no push or service-worker API in the portal's source, and no template or registry field that could
name another channel. Each scan has a self-test that flags an injected name, so none passes by finding
nothing.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
from pathlib import Path

import pytest

from apps.notifications.templates import REGISTRY, Placeholder, TemplateSpec

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
# Packages and SDKs of SMS, push, WhatsApp and messaging providers (a deny-list; add new providers here).
DENIED_PACKAGES = (
    "twilio", "vonage", "nexmo", "plivo", "messagebird", "sinch", "telnyx", "africastalking", "msg91",
    "textlocal", "fast2sms", "infobip", "bandwidth", "clicksend", "sendbird", "firebase-admin", "firebase",
    "pyfcm", "fcm-django", "pywebpush", "py-vapid", "django-push-notifications", "onesignal",
    "onesignal-sdk", "apns2", "aioapns", "pushbullet", "pusher", "web-push", "expo-server-sdk",
    "whatsapp", "pywhatkit", "django-webpush", "@firebase/messaging", "firebase-messaging",
    "react-native-push-notification", "@onesignal/node-onesignal", "web-push-notifications",
    # implementation review H L-5
    "exotel", "gupshup", "kaleyra", "exponent-server-sdk", "@vonage/server-sdk", "textmagic",
)  # fmt: skip
# Matched ignoring case: the browser call is `registration.pushManager.subscribe` (review H L-5).
DENIED_PORTAL_APIS = ("pushmanager", "notification.requestpermission", "serviceworker.register")
# A general AWS SDK may arrive with object storage (OD-03), so the SMS and push services are refused by the
# client they create, not by package (review H L-5).
DENIED_AWS_CLIENT = re.compile(
    r"""client\(\s*["'](sns|pinpoint|pinpoint-sms-voice(?:-v2)?|end-user-messaging)["']"""
)
TEST_FILE = re.compile(r"\.(test|spec)\.[jt]sx?$")
PORTAL_SOURCE = REPO / "admin-portal" / "src"


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def denied_in(names) -> list[str]:
    """The denied package names among `names` (compared as pip normalises them, and as scoped npm names)."""
    denied = {_normalise(d) for d in DENIED_PACKAGES}
    return sorted({n for n in names if _normalise(n) in denied})


def pyproject_names(text: str) -> list[str]:
    names = []
    for match in re.finditer(r'^\s*"([A-Za-z0-9_.\-]+)\s*(?:[<>=!~\[;].*)?"\s*,?\s*$', text, re.MULTILINE):
        names.append(match.group(1))
    return names


def lock_names(text: str) -> list[str]:
    return re.findall(r'^name = "([^"]+)"', text, re.MULTILINE)


def package_json_names(text: str) -> list[str]:
    data = json.loads(text)
    return [
        name
        for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
        for name in data.get(section, {})
    ]


def denied_imports(source: str) -> list[str]:
    hits = []
    for node in ast.walk(ast.parse(source)):
        modules = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            modules = [node.module]
        hits += [m for m in modules if denied_in([m.split(".")[0]])]
    return hits


def portal_hits(text: str) -> list[str]:
    lowered = text.lower()
    return [api for api in DENIED_PORTAL_APIS if api in lowered]


def aws_messaging_hits(source: str) -> list[str]:
    return [m.group(0) for m in DENIED_AWS_CLIENT.finditer(source)]


def is_portal_test_file(path: Path) -> bool:
    """A Vitest file or the shared test setup; a source file such as `Contest.tsx` is still scanned."""
    return bool(TEST_FILE.search(path.name)) or "test" in path.relative_to(PORTAL_SOURCE).parts[:1]


@pytest.mark.srs("AT-CNT-04", "FR-CNT-12")
def test_at_cnt_04_no_sms_push_or_messaging_package_is_a_dependency():
    """Mutation caught: any such package added to pyproject.toml, uv.lock or the portal's package.json."""
    declared = pyproject_names((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    assert declared, "the scan must read the dependency list (a parse that finds nothing proves nothing)"
    assert denied_in(declared) == []
    locked = lock_names((BACKEND / "uv.lock").read_text(encoding="utf-8"))
    assert "django" in locked and denied_in(locked) == []
    portal = package_json_names((REPO / "admin-portal" / "package.json").read_text(encoding="utf-8"))
    assert "react" in portal and denied_in(portal) == []


@pytest.mark.srs("AT-CNT-04", "FR-CNT-12")
def test_at_cnt_04_no_backend_module_imports_such_an_sdk():
    scanned = [
        path
        for root in (BACKEND / "apps", BACKEND / "config")
        for path in root.rglob("*.py")
        if ".venv" not in path.parts
    ]
    assert scanned
    offenders = {
        str(path.relative_to(BACKEND)): hits
        for path in scanned
        if (hits := denied_imports(path.read_text(encoding="utf-8")))
        or (hits := aws_messaging_hits(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


@pytest.mark.srs("AT-CNT-04", "FR-CNT-12")
def test_at_cnt_04_the_portal_uses_no_push_or_service_worker_api():
    sources = [p for p in PORTAL_SOURCE.rglob("*") if p.suffix in (".ts", ".tsx", ".js", ".jsx")]
    assert sources
    offenders = {
        str(path.relative_to(REPO)): hits
        for path in sources
        if not is_portal_test_file(path) and (hits := portal_hits(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


@pytest.mark.srs("AT-CNT-04", "FR-CNT-12")
def test_at_cnt_04_every_template_is_an_email_with_no_channel_attribute():
    """Mutation caught: a `channel`, `sms` or `push` field on a template spec or placeholder, or a template
    kind that names another medium."""
    fields = {f.name for f in dataclasses.fields(TemplateSpec)} | {
        f.name for f in dataclasses.fields(Placeholder)
    }
    assert not {name for name in fields if re.search(r"channel|sms|push|whatsapp|medium|transport", name)}
    assert REGISTRY
    for spec in REGISTRY.values():
        assert not re.search(r"\b(sms|push|whatsapp|text message)\b", f"{spec.label} {spec.trigger}", re.I)


def test_the_scans_flag_an_injected_name():
    """The self-test: each scan must be able to fail. Mutation caught: a scan that matches nothing."""
    assert denied_in(["Django", "Twilio"]) == ["Twilio"]
    assert denied_in(["firebase_admin", "pywebpush"]) == ["firebase_admin", "pywebpush"]
    assert denied_in(["django-push-notifications"]) == ["django-push-notifications"]
    assert pyproject_names('dependencies = [\n    "django>=5.2",\n    "twilio==9.0",\n]') == [
        "django",
        "twilio",
    ]
    assert denied_in(pyproject_names('dependencies = [\n    "twilio[extra]>=9",\n]')) == ["twilio"]
    assert denied_in(lock_names('[[package]]\nname = "vonage"\nversion = "1"')) == ["vonage"]
    assert denied_in(package_json_names('{"dependencies": {"web-push": "1"}}')) == ["web-push"]
    assert denied_imports("import twilio.rest") == ["twilio.rest"]
    assert denied_imports("from firebase_admin import messaging") == ["firebase_admin"]
    assert denied_imports("import json") == []
    assert portal_hits("navigator.serviceWorker.register('/sw.js')") == ["serviceworker.register"]
    assert portal_hits("Notification.requestPermission()") == ["notification.requestpermission"]
    assert portal_hits("new PushManager()") == ["pushmanager"]
    # implementation review H L-5: the real browser call is lower camel case
    assert portal_hits("await registration.pushManager.subscribe(options)") == ["pushmanager"]
    assert portal_hits("const email = 1") == []
    assert is_portal_test_file(PORTAL_SOURCE / "pages" / "x.test.tsx")
    assert is_portal_test_file(PORTAL_SOURCE / "test" / "setup.ts")
    assert not is_portal_test_file(PORTAL_SOURCE / "pages" / "Contest.tsx")
    assert not is_portal_test_file(PORTAL_SOURCE / "pages" / "Latest.tsx")
    assert aws_messaging_hits("boto3.client('sns')") == ["client('sns'"]
    assert aws_messaging_hits('session.client("pinpoint-sms-voice-v2")') == ['client("pinpoint-sms-voice-v2"']
    assert aws_messaging_hits("boto3.client('s3')") == []
    added = ["Exotel", "gupshup", "@vonage/server-sdk"]
    assert denied_in(added) == sorted(added)
    fake = dataclasses.make_dataclass("Fake", [("channel", str)])
    assert "channel" in {f.name for f in dataclasses.fields(fake)}
