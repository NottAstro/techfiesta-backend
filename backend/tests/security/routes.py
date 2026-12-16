"""TEST-ONLY helpers: walk every route of a URLconf (used by the CSRF walk now, and by the URL walk in T3-D).

A new route is covered automatically, because the walk reads the resolver rather than a hand-written list.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from django.urls import URLPattern, URLResolver, get_resolver
from django.urls.resolvers import RoutePattern
from rest_framework.views import APIView

UNSAFE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
_SAMPLES = {
    "int": "1",
    "str": "walk",
    "slug": "walk",
    "uuid": str(uuid.UUID(int=1)),
    "path": "walk",
    # 4.2a (plan §12.1, review M-1): the image route's converter admits only a generated name, so without a
    # matching sample the walks would reach the catch-all instead of the route.
    "imgname": "0" * 32 + ".png",
    # 4.6a1 (plan §9): the order and registration reference converters admit only a well-formed reference.
    "orref": "OR-00000000",
    "rgref": "RG-00000000",
    # 4.6c1 (plan §8): the team and invitation reference converters.
    "tmref": "TM-00000000",
    "ivref": "IV-00000000",
    # 4.6c2 (FR-TEAM-51): the review flag reference converter.
    "rfref": "RF-00000000",
    # 4.7b1 (plan 8): the announcement reference converter admits only `AN-` and 8 Crockford characters, so
    # the walks need a matching sample to reach the route instead of the catch-all (well formed, absent).
    "anref": "AN-ZZZZZZZZ",
}


@dataclass(frozen=True)
class Route:
    url: str  # a concrete URL that resolves to this route
    name: str | None
    callback: object

    @property
    def drf_view(self) -> type[APIView] | None:
        cls = getattr(self.callback, "cls", None)
        return cls if isinstance(cls, type) and issubclass(cls, APIView) else None

    def accepts(self, method: str) -> bool:
        """Whether the view has a handler for `method` (a 405 otherwise: nothing can change)."""
        view = self.drf_view
        if view is not None:
            return hasattr(view, method.lower())
        return True  # plain Django views are treated as accepting everything


def _sample(fragment: str, is_route: bool) -> str:
    if is_route:
        return re.sub(r"<(?:(\w+):)?\w+>", lambda m: _SAMPLES.get(m.group(1) or "str", "walk"), fragment)
    return re.sub(r"\(\?P<\w+>[^)]*\)", "walk", fragment).lstrip("^").rstrip("$")


def walk(urlconf: str) -> list[Route]:
    routes: list[Route] = []

    def visit(patterns, prefix: str) -> None:
        for entry in patterns:
            fragment = _sample(str(entry.pattern), isinstance(entry.pattern, RoutePattern))
            if isinstance(entry, URLResolver):
                visit(entry.url_patterns, prefix + fragment)
            elif isinstance(entry, URLPattern):
                routes.append(Route(url="/" + prefix + fragment, name=entry.name, callback=entry.callback))

    visit(get_resolver(urlconf).url_patterns, "")
    return routes


ALL_METHODS = ("GET", "HEAD", "OPTIONS", *UNSAFE_METHODS)


def gate_violations(
    urlconf: str,
    client,
    *,
    allowed: frozenset[str],
    refusal_code: str,
    status: int,
    open_reads: frozenset[str] = frozenset(),
) -> list:
    """Call every route with every method as `client` (a restricted account) and list each policy breach.

    `client` may also be a zero-argument callable returning a freshly signed-in client: needed when the walk
    includes a real allowlisted route that ends the session (`POST /api/auth/logout`, Task 7).

    - a route outside the allowlist must be refused with `refusal_code`;
    - an allowlisted route must not be refused by the gate;
    - a route in `open_reads` (public content, SD-103 O-1) must not be refused for GET and HEAD, and must be
      refused like any other route for every other method (4.1, TD-38);
    - each allowlisted name must belong to exactly one route (an alias under the same name would be let in).
    """
    from django.urls import resolve

    violations = []
    routes = walk(urlconf)
    names = [resolve(route.url, urlconf=urlconf).view_name for route in routes]
    for name in allowed:
        if names.count(name) > 1:
            violations.append(f"allowlisted name {name!r} is used by {names.count(name)} routes")
    for route, view_name in zip(routes, names, strict=True):
        for method in ALL_METHODS:
            try:
                response = (client() if callable(client) else client).generic(method, route.url)
            except Exception as exc:  # noqa: BLE001  (a view that runs at all is reported, not raised)
                violations.append(f"{method} {route.url} ({view_name}) reached the view: {exc!r}")
                continue
            refused = response.status_code == status and (
                method == "HEAD" or response.json().get("code") == refusal_code
            )
            let_in = view_name in allowed or (view_name in open_reads and method in ("GET", "HEAD"))
            if let_in and refused:
                violations.append(f"{method} {route.url} ({view_name}) is allowlisted but refused")
            elif not let_in and not refused:
                violations.append(f"{method} {route.url} ({view_name}) answered {response.status_code}")
    return violations
