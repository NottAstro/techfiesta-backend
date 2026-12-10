"""TEST-ONLY URLconf that violates the gate policy, to prove the URL walk catches it (T3-D).

A newly added endpoint re-uses an allowlisted name at another path. The gate matches names, so this endpoint
would be reachable in a restricted state: the walk must report it.
"""

from __future__ import annotations

from django.urls import path

from config.urls import handler400, handler404, handler500  # noqa: F401
from tests.security.gate_probe_urls import probe
from tests.security.gate_probe_urls import urlpatterns as gate_urlpatterns

urlpatterns = [
    # The violation: a new endpoint under an allowlisted name.
    path("probe/new-reports-endpoint", probe, name="auth-me"),
    *gate_urlpatterns,
]
