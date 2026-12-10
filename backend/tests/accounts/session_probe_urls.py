"""TEST-ONLY URLconf for the session engine (Phase 2 Task 3). Never imported by the application.

The real sign-in endpoint is Task 7. Until then these probes drive the real middleware stack and real
cookies: `sign-in` calls `django.contrib.auth.login()` exactly as the endpoint will. Django's test-client
`force_login()` cannot be used, because it saves an anonymous session first, which the engine refuses (SD-24).
"""

from __future__ import annotations

from django.contrib.auth import login
from django.db import connection
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.accounts.models import Account, AccountSession
from apps.accounts.sessions import end_current_session
from config.urls import handler400, handler404, handler500  # noqa: F401  (the real error handlers)
from tests.db_guard import connect_guarded


@csrf_exempt  # test-only probe; CSRF enforcement is Task 3 checkpoint T3-C
@require_POST
def sign_in(request):
    login(request, Account.objects.get(pk=request.POST["account"]))
    return JsonResponse({"ok": True})


def whoami(request):
    return JsonResponse({"account": request.user.pk if request.user.is_authenticated else None})


def touch(request):
    request.session["touches"] = request.session.get("touches", 0) + 1
    return JsonResponse({"ok": True})


def write_anonymous(request):
    request.session["anonymous_value"] = 1  # an anonymous request asking for a stored session
    return JsonResponse({"ok": True})


def delete_own_session_then_touch(request):
    touches = request.session.get("touches", 0)  # the session is loaded, as for any authenticated request
    # Deleted while this request holds it, e.g. by a concurrent logout or server-side invalidation.
    AccountSession.objects.filter(session_key=request.session.session_key).delete()
    request.session["touches"] = touches + 1
    return JsonResponse({"ok": True})


def sign_out(request):
    end_current_session(request)  # the service the Task 7 logout endpoint will call
    return JsonResponse({"ok": True})


def invalidate_elsewhere_then_touch(request):
    """A second, independent connection invalidates this session while this request is using it."""
    touches = request.session.get("touches", 0)  # loaded by this request's own connection
    db = connection.settings_dict
    with connect_guarded(
        host=db["HOST"],
        port=db["PORT"],
        dbname=db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        autocommit=True,
    ) as other:
        other.execute("SET lock_timeout = '5s'")  # fail fast rather than hang if a row lock is ever held
        other.execute(
            "DELETE FROM accounts_accountsession WHERE session_key = %s", [request.session.session_key]
        )
    request.session["touches"] = touches + 1  # this request now tries to save the invalidated session
    return JsonResponse({"ok": True})


urlpatterns = [
    path("probe/sign-in", sign_in),
    path("probe/sign-out", sign_out),
    path("probe/invalidate-elsewhere-then-touch", invalidate_elsewhere_then_touch),
    path("probe/whoami", whoami),
    path("probe/touch", touch),
    path("probe/write-anonymous", write_anonymous),
    path("probe/delete-own-session-then-touch", delete_own_session_then_touch),
]
