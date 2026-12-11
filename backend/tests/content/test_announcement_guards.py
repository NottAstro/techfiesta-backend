# ruff: noqa: E501, S101  (test assertions)
"""Structural guards of 4.7b1 (plan 13; AN-15; FR-CNT-12, FR-CNT-16): who may read the preference, who may queue in
bulk, no `**` into the services, and no second channel."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
APPS = BACKEND / "apps"
PREFERENCE_READERS = {
    "apps/notifications/preferences.py",
    "apps/content/announcement_email.py",
    "apps/content/fanout.py",
}
DEFINERS = {"apps/notifications/models.py"}


def _python_files():
    for path in APPS.rglob("*.py"):
        rel = path.relative_to(BACKEND).as_posix()
        if "/migrations/" in rel:
            continue
        yield rel, ast.parse(path.read_text(encoding="utf-8"))


def _mentions(tree: ast.AST, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name:
            return True
        if isinstance(node, ast.Attribute) and node.attr == name:
            return True
        if isinstance(node, ast.ImportFrom) and any(a.name == name for a in node.names):
            return True
    return False


@pytest.mark.srs("FR-CNT-16", "AT-CNT-06", scope="infrastructure")
def test_only_the_announcement_path_reads_the_notification_preference():
    """AN-15. Mutation caught: a transactional email (a code, a payment confirmation, a QR) reading the
    preference: it would be suppressible."""
    users = {rel for rel, tree in _python_files() if _mentions(tree, "NotificationPreference")}
    assert users == PREFERENCE_READERS, sorted(users ^ PREFERENCE_READERS)


@pytest.mark.srs("FR-CNT-11", scope="infrastructure")
def test_only_the_fan_out_calls_queue_bulk():
    calls = set()
    for rel, tree in _python_files():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if name == "queue_bulk":
                    calls.add(rel)
    assert calls == {"apps/content/fanout.py"}


@pytest.mark.srs("FR-CNT-6", scope="infrastructure")
def test_no_view_or_service_call_unpacks_keywords_into_a_service():
    """TD-49 (a): every service call names its arguments."""
    for rel in (
        "apps/content/announcement_views.py",
        "apps/notifications/views.py",
        "apps/content/fanout.py",
        "apps/content/announcements.py",
        "apps/notifications/preferences.py",
    ):
        tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                assert all(kw.arg is not None for kw in node.keywords), (rel, node.lineno)


@pytest.mark.srs("AT-CNT-04", "FR-CNT-12", scope="infrastructure")
def test_the_announcement_modules_import_no_sms_push_or_mail_library():
    banned = ("twilio", "smtplib", "django.core.mail", "firebase", "fcm", "pywebpush", "vonage")
    for rel in (
        "apps/content/announcement_email.py",
        "apps/content/fanout.py",
        "apps/content/announcements.py",
        "apps/notifications/preferences.py",
    ):
        tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            assert not [n for n in names if n.startswith(banned)], (rel, names)
