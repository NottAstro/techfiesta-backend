"""Owner requirement (accommodation directive, 4.5 coordinator message): no dummy payment success and no
simulated
successful transaction in production application code. Three hard guards, each proven here:

1. the fake gateway may be selected only when DEBUG is true or the test settings allow it: anywhere else it
is a
   system check ERROR at startup (and `prod.py` refuses it outright);
2. the fake gateway's "simulate" helpers live in `adapters/fake_simulator.py`, which production code never
imports
   (an AST guard), and the fake ADAPTER itself defines none of them;
3. with no real adapter configured (or the fake not allowed), payment initiation refuses, fail closed (503,
nothing
   written), and every webhook fails verification; it never falls back to the fake.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.checks import Error, run_checks
from django.test import override_settings

from apps.idempotency.models import IdempotencyRecord
from apps.payments.adapters import fake_simulator as sim
from apps.payments.adapters.registry import AdapterUnavailable, get_adapter
from apps.payments.models import Payment, WebhookReceipt
from tests.payments import stub
from tests.payments.helpers import capture_event, initiate, payer, signed_in, webhook

pytestmark = [pytest.mark.srs("FR-PAY-5", "FR-PAY-4", scope="infrastructure")]
BACKEND = Path(__file__).resolve().parents[2]
APPS = BACKEND / "apps"
SIMULATOR_HELPERS = {"capture", "event_body", "signed_headers", "signature_header", "reset"}
# The only modules that may import the simulator: itself, and the development command (which refuses to run
# unless
# the fake gateway is allowed).
SIMULATOR_IMPORTERS = {
    "payments/adapters/fake_simulator.py",
    "payments/management/commands/payments_fake_settle.py",
}
# The only module that may import the fake ADAPTER: the registry, lazily, after `fake_allowed()` says yes.
FAKE_IMPORTERS = {"payments/adapters/registry.py", "payments/adapters/fake_simulator.py"}


def payment_checks() -> list:
    return [m for m in run_checks() if m.id == "payments.E001"]


# --- 1. the system check
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("debug", "allowed", "provider", "errors"),
    [
        (False, False, "fake", 1),  # production-type: DEBUG off, not the test settings -> ERROR
        (True, False, "fake", 0),  # development: DEBUG on
        (False, True, "fake", 0),  # the test settings
        (False, False, "none", 0),  # no adapter is fine (payments refuse)
        (False, False, "razorpay", 0),  # a live provider is not this check's business
    ],
)
def test_the_fake_gateway_is_a_check_error_outside_debug_and_the_test_settings(
    debug, allowed, provider, errors
):
    with override_settings(DEBUG=debug, PAYMENT_FAKE_ALLOWED=allowed, PAYMENT_PROVIDER=provider):
        found = payment_checks()
    assert len(found) == errors
    assert all(isinstance(m, Error) for m in found)  # an ERROR, not a warning


def _prod_env(**extra) -> dict:
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "TF_TRUSTED_PROXY_COUNT": "0",
        "TF_CREDENTIAL_HMAC_KEY": "x" * 40,
        "TF_SETUP_LINK_BASE_URL": "https://admin.test.invalid/setup",
        "TF_PRIVATE_MEDIA_ROOT": "/nonexistent-testonly",
        "TF_CACHE_URL": "redis://127.0.0.1:1/1",
    }
    env.pop("TF_PAYMENT_PROVIDER", None)
    env.update(extra)
    return env


def test_production_settings_refuse_the_fake_at_startup_and_default_to_no_adapter():
    code = "import django; django.setup(); from django.conf import settings; print(settings.PAYMENT_PROVIDER)"
    refused = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        env=_prod_env(TF_PAYMENT_PROVIDER="fake"),
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert refused.returncode != 0 and "must not be 'fake' in production" in refused.stderr
    default = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], env=_prod_env(), cwd=BACKEND, capture_output=True, text=True, timeout=90
    )
    assert default.returncode == 0 and default.stdout.strip() == "none", default.stderr


# --- 2. production code never imports the simulator
# -------------------------------------------------------------


def _imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            found.add(base)
            found |= {f"{base}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return found


def test_only_the_dev_command_imports_the_simulator_and_only_the_registry_imports_the_fake_adapter():
    simulator, adapter = set(), set()
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(APPS).as_posix()
        names = _imports(path.read_text(encoding="utf-8"))
        if any(name.endswith("fake_simulator") for name in names):
            simulator.add(rel)
        if any(name.endswith(("adapters.fake", "adapters import fake")) or name == "fake" for name in names):
            adapter.add(rel)
    assert simulator <= SIMULATOR_IMPORTERS
    assert adapter <= FAKE_IMPORTERS | {"payments/adapters/fake_simulator.py"}


def test_the_registry_imports_the_fake_adapter_only_inside_the_gate():
    tree = ast.parse((APPS / "payments/adapters/registry.py").read_text(encoding="utf-8"))
    top_level = [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]
    assert not any("fake" in ast.unparse(n) for n in top_level)  # no module-level import of the fake
    source = (APPS / "payments/adapters/registry.py").read_text(encoding="utf-8")
    assert source.index("fake_allowed()") < source.index("from .fake import FakeAdapter")


def test_the_fake_adapter_module_defines_no_simulation_helper():
    tree = ast.parse((APPS / "payments/adapters/fake.py").read_text(encoding="utf-8"))
    defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    assert defined.isdisjoint(SIMULATOR_HELPERS)
    assert SIMULATOR_HELPERS <= {n for n in dir(sim)}  # they live in the simulator


def test_the_import_guard_recognises_an_offender():
    assert any(
        n.endswith("fake_simulator")
        for n in _imports("from apps.payments.adapters import fake_simulator as s")
    )
    assert any(n.endswith("fake_simulator") for n in _imports("import apps.payments.adapters.fake_simulator"))


# --- 3. no adapter: initiation refuses, never falls back
# --------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.urls("tests.security.probe_urls")
@pytest.mark.parametrize(
    "configured",
    [
        {"PAYMENT_PROVIDER": "none"},  # production default: no adapter
        {"PAYMENT_PROVIDER": "razorpay"},  # a provider whose adapter is not built yet
        {"PAYMENT_PROVIDER": "fake", "PAYMENT_FAKE_ALLOWED": False, "DEBUG": False},  # the fake, not allowed
    ],
)
def test_initiation_with_no_real_adapter_answers_503_and_writes_nothing(probe, configured):
    account = payer()
    target = stub.make_target(account.pk)
    with override_settings(**configured):
        with pytest.raises(AdapterUnavailable):
            get_adapter()
        response = initiate(signed_in(account), target)
        assert response.status_code == 503 and response["Retry-After"]
        assert response.json()["code"] == "SERVER_ERROR"
        assert (Payment.objects.count(), IdempotencyRecord.objects.count()) == (0, 0)  # nothing was written


@pytest.mark.django_db
@pytest.mark.urls("tests.security.probe_urls")
def test_with_no_adapter_every_webhook_fails_verification_even_a_perfectly_signed_one(probe):
    account = payer()
    from tests.payments.helpers import started

    payment = started(signed_in(account), stub.make_target(account.pk))
    body = capture_event(payment)
    headers = sim.signed_headers(body)
    with override_settings(PAYMENT_PROVIDER="none"):
        assert webhook(body, headers=headers).status_code == 400
    assert WebhookReceipt.objects.count() == 0 and Payment.objects.get(pk=payment.pk).state == "PENDING"
