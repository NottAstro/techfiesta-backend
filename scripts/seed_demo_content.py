#!/usr/bin/env python3
"""Fill the running DISPOSABLE demo stack (`scripts/test-isolated.sh serve`) with demonstration data: the confirmed TechFiesta'27 event names (no invented details) and fictional supporting content.

Everything goes through the real HTTP API as the demo Admin (`demo-admin@example.test`, real session cookie and
CSRF token), so every record also produces its real audit rows. Run it once per fresh stack, after
`scripts/seed_demo_accounts.py`.

Refuses (exit 1) unless: TF_DEMO_SEED=disposable-only; the base URL is http://127.0.0.1:8000 (loopback only);
TF_DEMO_PASSWORD is a per-run `testonly-demo-<18 hex>` password; TF_DEMO_RUN_DIR is the `.test-runs/<run>` folder
of a live serve run whose demo-credentials.txt holds that password and which has no `stop` file; and the festival
name is still unset. `scripts/test-isolated.sh serve` runs it automatically. Stops with exit 1 at the first
failed write. The password is never printed. Standard library only. Every person, organisation and address is
fictional (example.test); the campus names are placeholders, not the NMIMS campus list (OD-14).
"""

# ruff: noqa: E501  (demonstration text and long prose lines)

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_walk import Client  # noqa: E402  (reuse the walk's cookie and CSRF client; the walk is not modified)

BASE = "http://127.0.0.1:8000"
ADMIN_EMAIL = "demo-admin@example.test"
PARTICIPANT_EMAIL = "demo-participant@example.test"
RUN = uuid.uuid4().hex[:8]  # idempotency keys are unique per run


def refuse(reason: str) -> None:
    sys.exit(f"seed_demo_content: refusing to run: {reason}")


def fail(step: str, status: int, payload: dict) -> None:
    detail = f"HTTP {status}"
    if payload.get("code"):
        detail += f" {payload['code']}"
    if payload.get("message"):
        detail += f": {payload['message']}"
    if payload.get("errors"):
        detail += f" errors={payload['errors']}"
    sys.exit(
        f"seed_demo_content: FAILED at '{step}' ({detail}). Nothing further was created."
    )


class Seeder:
    def __init__(self, client: Client) -> None:
        self.api = client
        self.counts: dict[str, list[str]] = {}

    def write(
        self,
        step: str,
        method: str,
        path: str,
        body: dict,
        *,
        ok_status=(200, 201),
        headers=None,
    ) -> dict:
        status, payload, _ = self.api.call_full(method, path, body, headers=headers)
        if status not in ok_status or payload.get("ok") is False:
            fail(step, status, payload)
        return payload

    def read(self, step: str, path: str) -> dict:
        status, payload = self.api.call("GET", path)
        if status != 200:
            fail(step, status, payload)
        return payload

    def made(self, kind: str, name: str) -> None:
        self.counts.setdefault(kind, []).append(name)


def sign_in(password: str) -> Client:
    client = Client(BASE, "demo-admin")
    if client.bootstrap() != 401:
        sys.exit(
            "seed_demo_content: the backend did not answer GET /api/auth/me with 401 (is the serve stack up?)"
        )
    status, payload = client.call(
        "POST", "/auth/login", {"id": ADMIN_EMAIL, "password": password}
    )
    if status != 200:
        fail("sign in as the demo Admin", status, payload)
    status, me = client.call("GET", "/auth/me")
    if status != 200 or me.get("account", {}).get("role") != "ADMIN":
        fail("confirm the signed-in account is an Admin", status, me)
    return client


# --- 1. festival configuration --------------------------------------------------------------------------------


def seed_festival(s: Seeder) -> None:
    config = s.read("read the festival configuration", "/admin/config")
    if (config.get("config") or {}).get("festival_name"):
        refuse("the festival name is already set (run this once per fresh serve stack)")
    s.write(
        "set the festival details",
        "PATCH",
        "/admin/config",
        {
            "version": config["version"],
            "reason": "Demo setup: festival identity (no theme, tagline or dates are set)",
            "festival_name": "NMIMS TechFiesta'27",
            "edition": "2027 Edition",
            "contact_email": "demo@example.test",
        },
        ok_status=(200,),
    )
    s.made(
        "festival configuration",
        "NMIMS TechFiesta'27, 2027 Edition (theme, tagline and dates left unset)",
    )


# --- 2. campuses and categories --------------------------------------------------------------------------------


def seed_catalogue(s: Seeder) -> dict[str, int]:
    for order, name in enumerate(("Demo Campus North", "Demo Campus South"), start=1):
        s.write(
            f"create campus {name}",
            "POST",
            "/admin/campuses",
            {
                "name": name,
                "display_order": order,
                "reason": "Demo setup: placeholder campus (OD-14 list is owner data)",
            },
            ok_status=(201,),
        )
        s.made("campuses", name)
    categories: dict[str, int] = {}
    for order, name in enumerate(CATEGORY_NAMES, start=1):
        body = s.write(
            f"create category {name}",
            "POST",
            "/admin/event-categories",
            {
                "name": name,
                "display_order": order,
                "reason": "Demo setup: event category",
            },
            ok_status=(201,),
        )
        categories[name] = body["category"]["id"]
        s.made("event categories", name)
    return categories


# --- 3. events (the confirmed catalogue; no invented details) -------------------------------------------------

CATEGORY_NAMES = ("Technical and Main Events", "E-Sports Events")
CONFIRMED_EVENTS = {
    "Technical and Main Events": (
        "Treasure Hunt – Decode the Unknown",
        "Fly Race Conquer (Drone-O-Mania)",
        "Trade Rush – Buy. Sell. Outsmart.",
        "Keystone – Flash the Keys. Escape the Room.",
        "The Last Testcase – Algorithmic Survival",
        "Ghost in the Packet – Trace. Exploit. Capture.",
        "NMShark – Pitch. Negotiate. Dominate.",
        "Hackathon – 24 Hrs",
    ),
    "E-Sports Events": (
        "Valorant",
        "Minecraft Bedwars",
        "Minecraft Border Shrink PVP",
        "BGMI",
        "FIFA – Solo + Doubles",
        "ARVR Games",
        "F1 Racing",
    ),
}
PUBLISH_REASON = "Confirmed TechFiesta'27 event (details to be announced)"


def slugify(title: str) -> str:
    """A mechanical slug: lower-case ASCII letters and digits, runs of anything else become one hyphen."""
    ascii_title = (
        unicodedata.normalize("NFKD", title)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-")


def seed_events(s: Seeder, categories: dict[str, int]) -> None:
    """Create each confirmed event with only what the API requires (title, slug) plus its category, then publish.

    Everything else takes the backend's defaults (SOLO, FREE with fee 0, no capacity limit, no description,
    no dates, no schedule, zero coin rewards). Registration is never opened.
    """
    for category_name, titles in CONFIRMED_EVENTS.items():
        for title in titles:
            body = s.write(
                f"create event {title}",
                "POST",
                "/admin/events",
                {
                    "title": title,
                    "slug": slugify(title),
                    "category_id": categories[category_name],
                    "reason": "Confirmed TechFiesta'27 event name (details to be announced)",
                },
                ok_status=(201,),
            )
            event = body["event"]
            body = s.write(
                f"publish {title}",
                "POST",
                f"/admin/events/{event['id']}/transition",
                {
                    "to": "PUBLISHED",
                    "expected_state": event["state"],
                    "reason": PUBLISH_REASON,
                },
                ok_status=(200,),
            )
            s.made(f"events: {category_name}", f"{title} [{body['event']['state']}]")


# --- 4. public content -----------------------------------------------------------------------------------------


def seed_content(s: Seeder) -> None:
    tiers: dict[str, int] = {}
    for order, (name, description) in enumerate(
        (
            ("Gold Partner", "Our **largest** demonstration partners."),
            ("Silver Partner", "Supporting partners (fictional)."),
            ("Community Partner", "Local community supporters (fictional)."),
        ),
        start=1,
    ):
        body = s.write(
            f"create sponsor tier {name}",
            "POST",
            "/admin/sponsor-tiers",
            {
                "name": name,
                "description": description,
                "display_order": order,
                "reason": "Demo setup: sponsor tier",
            },
            ok_status=(201,),
        )
        tiers[name] = body["tier"]["id"]
        s.made("sponsor tiers", name)

    for order, (name, tier, url) in enumerate(
        (
            (
                "Sample Sponsor Co.",
                "Gold Partner",
                "https://sample-sponsor.example.test",
            ),
            (
                "Placeholder Labs Ltd.",
                "Silver Partner",
                "https://placeholder-labs.example.test",
            ),
            (
                "Imaginary Foods Pvt. Ltd.",
                "Community Partner",
                "https://imaginary-foods.example.test",
            ),
        ),
        start=1,
    ):
        s.write(
            f"create sponsor {name}",
            "POST",
            "/admin/sponsors",
            {
                "name": name,
                "tier_id": tiers[tier],
                "website_url": url,
                "display_order": order,
                "is_active": True,
                "reason": "Demo setup: fictional sponsor",
            },
            ok_status=(201,),
        )
        s.made("sponsors", name)

    speakers = (
        {
            "kind": "SPEAKER",
            "name": "Dr. A. Sample",
            "title": "Professor of Imaginary Engineering",
            "organisation": "Sample Institute of Technology",
            "biography": "Dr. Sample works on **fictional** systems and enjoys explaining them to students.",
            "display_order": 1,
            "is_active": True,
        },
        {
            "kind": "JUDGE",
            "name": "Ms. B. Example",
            "title": "Principal Engineer",
            "organisation": "Placeholder Labs Ltd.",
            "biography": "Ms. Example judges demonstrations and has opinions about *good* demos.",
            "display_order": 2,
            "is_active": True,
        },
    )
    for speaker in speakers:
        s.write(
            f"create speaker {speaker['name']}",
            "POST",
            "/admin/speakers",
            {**speaker, "reason": "Demo setup: fictional speaker"},
            ok_status=(201,),
        )
        s.made("speakers and judges", speaker["name"])

    faqs = (
        (
            "Who can take part?",
            "Who can take part in each event will be announced with its details.",
            "Registration",
        ),
        (
            "How do I register for an event?",
            "Registration is **not open yet**. It will open on the festival website once event details are confirmed.",
            "Registration",
        ),
        (
            "What are TechFiesta coins?",
            "TechFiesta coins are the festival's reward points. Details will be announced.",
            "Coins",
        ),
        (
            "Where do I find the schedule?",
            "The schedule will be published on the Schedule page once timings are confirmed.",
            "Schedule",
        ),
    )
    for order, (question, answer, category) in enumerate(faqs, start=1):
        s.write(
            f"create FAQ entry '{question}'",
            "POST",
            "/admin/faq",
            {
                "question": question,
                "answer": answer,
                "keywords": [word for word in category.lower().split()],
                "category": category,
                "display_order": order,
                "is_published": True,
                "reason": "Demo setup: FAQ entry",
            },
            ok_status=(201,),
        )
        s.made("FAQ entries", question)


# --- 5. coins --------------------------------------------------------------------------------------------------


def seed_coins(s: Seeder) -> str:
    listing = s.read(
        "find the demo participant",
        f"/admin/accounts?q={PARTICIPANT_EMAIL}&role=PARTICIPANT",
    )
    rows = [
        r
        for r in listing.get("results", [])
        if (r.get("email") or "").lower() == PARTICIPANT_EMAIL
    ]
    if not rows or not rows[0].get("unique_user_id"):
        fail(
            "find the demo participant (was seed_demo_accounts.py run?)",
            404,
            {"message": "no such participant"},
        )
    uid = rows[0]["unique_user_id"]
    for number, (kind, amount, reason) in enumerate(
        (
            ("MANUAL_CREDIT", 500, "Demo welcome credit"),
            ("MANUAL_CREDIT", 250, "Demo credit for volunteering at the orientation"),
            ("MANUAL_DEBIT", 50, "Demo correction of a duplicate credit"),
        ),
        start=1,
    ):
        body = s.write(
            f"coin {kind.lower()} of {amount}",
            "POST",
            "/admin/coins/adjust",
            {"unique_user_id": uid, "kind": kind, "amount": amount, "reason": reason},
            ok_status=(201,),
            headers={"Idempotency-Key": f"demo-seed-{RUN}-{number}"},
        )
        if (body.get("request") or {}).get("state") != "APPLIED":
            fail(
                f"coin {kind.lower()} applied at once",
                201,
                {"message": "the request is not APPLIED"},
            )
        s.made("coin entries", f"{kind} {amount} for {PARTICIPANT_EMAIL}")
    balance = s.read(
        "read the participant's coin balance", f"/admin/coins/participants/{uid}"
    )
    s.made("coin balance", str((balance.get("balance") or {}).get("available_balance")))
    return uid


# --- 5b. a request that waits for approval, and the test-harness campus (both optional) -------------------------


def seed_pending_request(password: str, uid: str, s: Seeder) -> None:
    """A Coin Manager's adjustment waits for the Admin (no threshold set): the Admin approves it live."""
    email = "demo-coin-manager@example.test"
    manager = Client(BASE, "demo-coin-manager")
    manager.bootstrap()
    status, _ = manager.call("POST", "/auth/login", {"id": email, "password": password})
    if status != 200:
        print(
            f"seed_demo_content: note: pending request not staged (coin manager sign-in HTTP {status})"
        )
        return
    status, body, _ = manager.call_full(
        "POST",
        "/admin/coins/adjust",
        {
            "unique_user_id": uid,
            "kind": "MANUAL_CREDIT",
            "amount": 150,
            "reason": "Sample coin credit awaiting Admin approval (demonstration)",
        },
        headers={"Idempotency-Key": f"demo-seed-{RUN}-pending"},
    )
    request = body.get("request") or {}
    if status != 202 or request.get("state") != "PENDING_APPROVAL":
        print(
            f"seed_demo_content: note: pending request not staged (HTTP {status} {body.get('code', '')})"
        )
        return
    s.made(
        "requests waiting for approval",
        f"MANUAL_CREDIT 150 (request {request.get('id')})",
    )


def hide_test_campus(s: Seeder) -> None:
    status, listing = s.api.call("GET", "/admin/campuses?page_size=200")
    rows = (
        [r for r in listing.get("results", []) if r.get("name") == "Walk Test Campus"]
        if status == 200
        else []
    )
    if not rows:
        print("seed_demo_content: note: no 'Walk Test Campus' to hide")
        return
    status, body, _ = s.api.call_full(
        "PATCH",
        f"/admin/campuses/{rows[0]['id']}",
        {
            "is_active": False,
            "reason": "Hide the test-harness campus in the demonstration",
        },
    )
    if status == 200:
        s.made("campuses deactivated", "Walk Test Campus")
    else:
        print(
            f"seed_demo_content: note: test campus not hidden (HTTP {status} {body.get('code', '')})"
        )


# --- 6. a Volunteer (optional) ---------------------------------------------------------------------------------


def seed_volunteer(s: Seeder) -> None:
    status, payload, _ = s.api.call_full(
        "POST",
        "/admin/accounts",
        {
            "name": "Demo Volunteer Sample",
            "email": "demo-volunteer-new@example.test",
            "role": "VOLUNTEER",
        },
    )
    if status == 201:
        s.made("volunteer accounts (password setup pending)", "Demo Volunteer Sample")
    else:  # optional step: report and carry on
        print(
            f"seed_demo_content: note: optional Volunteer not created (HTTP {status} {payload.get('code', '')})"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=BASE)
    args = parser.parse_args()
    if os.environ.get("TF_DEMO_SEED") != "disposable-only":
        refuse("TF_DEMO_SEED=disposable-only is not set")
    if args.base.rstrip("/") != BASE:
        refuse(f"the base URL must be {BASE} (loopback only)")
    password = os.environ.get("TF_DEMO_PASSWORD", "")
    if len(password) < 12:
        refuse("TF_DEMO_PASSWORD must be set (at least 12 characters)")
    # Demo review M1: 127.0.0.1:8000 is also the development server's default address, so the URL alone cannot
    # tell the disposable stack from the development one. Require a LIVE `serve` run of scripts/test-isolated.sh:
    # its run folder under .test-runs/, its credentials file holding this exact per-run test-only password, and
    # no `stop` file yet. That password exists only on the disposable database (seed_demo_accounts.py checks the
    # disposable port before creating the accounts).
    if not re.fullmatch(r"testonly-demo-[0-9a-f]{18}", password):
        refuse(
            "TF_DEMO_PASSWORD is not a per-run test-only password from scripts/test-isolated.sh serve"
        )
    runs = (Path(__file__).resolve().parents[1] / ".test-runs").resolve()
    run_dir = Path(os.environ.get("TF_DEMO_RUN_DIR", "")).resolve()
    if run_dir.parent != runs or not (run_dir / "demo-credentials.txt").is_file():
        refuse(
            "TF_DEMO_RUN_DIR must be the .test-runs/<run> folder of a live `serve` run"
        )
    if (run_dir / "stop").exists():
        refuse("that serve run has been asked to stop")
    if f"Password for every demo account: {password}" not in (
        run_dir / "demo-credentials.txt"
    ).read_text(encoding="utf-8"):
        refuse("TF_DEMO_PASSWORD does not belong to that serve run")

    s = Seeder(sign_in(password))
    seed_festival(s)
    categories = seed_catalogue(s)
    seed_events(s, categories)
    seed_content(s)
    uid = seed_coins(s)
    seed_pending_request(password, uid, s)
    hide_test_campus(s)
    seed_volunteer(s)

    print("seed_demo_content: done. Created through the real API as the demo Admin:")
    for kind, names in s.counts.items():
        print(f"  {kind}: {len(names)}  ({'; '.join(names)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
