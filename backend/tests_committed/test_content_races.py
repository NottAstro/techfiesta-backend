# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Content writes and public reads under concurrency, on real worker connections that commit (4.2a plan §10;
CS-17, CS-18, R2, R3; G6a). Run as its own session: `pytest tests_committed`.

Seven named races, each running the real services on their own connections, both committing:

1. two PATCHes of one FAQ entry at the same version: one 200, one 409, one audit row;
2. a tier delete against a sponsor create into that tier, in both orders, paused at `after_tier_locked`;
3. two logo uploads to one sponsor at the same version: one 200, one 409, exactly one image row;
4. a sponsor delete against a logo upload, in both orders: never an image without an owner;
5. a content write against the Admin's suspension, in both orders: refused, or both complete, no deadlock;
6. a speaker linked to an event against an Admin's confirmed slug change on that event, in both orders (R3);
7. `GET /api/sponsors` paused between the tier read and the sponsor read while a sponsor moves tier: the body
  is one committed state.

Each race cleans up in teardown as the owner role (images, then owners, then tiers, then the events made
here); its audit rows stay (append-only). Reads go through `observer`, outside every transaction."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts import passwords
from apps.accounts.models import Account, AccountState
from apps.audit import service as audit
from apps.content import locks as content_locks
from apps.content import public, services
from apps.events import lifecycle
from apps.events import locks as event_locks
from apps.events import service as events_service
from apps.events.models import RegisterableEvent
from apps.festival.models import EventCategory
from tests.content.test_content_images_fixtures import png_plain
from tests_committed.race import active_admin, committed, pause_race, suspend

pytestmark = [
    pytest.mark.django_db,
    # Cited at infrastructure scope (a race proves the ordering, not the requirement's full behaviour).
    pytest.mark.srs("FR-CNT-17", "FR-CNT-21", "FR-CNT-24", "FR-API-10", scope="infrastructure"),
]

DELETE_ORDER = (
    "content_contentimage",
    "content_sponsor",
    "content_speaker",
    "content_faqentry",
    "content_sponsortier",
    "events_eventslugalias",
    "events_eventconfigversion",
    "events_eventgate",
    "events_registerableevent",
)


@pytest.fixture(autouse=True)
def cleanup(observer):
    """Owner-role teardown: images, then owners, then tiers, then the events and categories these races
    made."""
    yield
    observer.execute("SET lock_timeout = '15s'")  # fail fast rather than hang if a worker left a lock behind
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in DELETE_ORDER:
            observer.execute(f"DELETE FROM {table}")
        observer.execute("DELETE FROM festival_eventcategory WHERE name LIKE 'Race %'")


def _actor(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def _meta() -> dict:
    return {"correlation_id": uuid.uuid4(), "source_address": None}


def _name(prefix: str = "Race") -> str:
    return f"{prefix} {uuid.uuid4().hex[:10]}"


# --- committed setup (each runs on its own connection) --------------------------------------------


def make_tier(admin: int, **fields) -> int:
    return committed(
        lambda: services.create(services.TIER, {"name": _name(), **fields}, actor=_actor(admin), **_meta()).pk
    )


def make_sponsor(admin: int, tier: int, **fields) -> int:
    return committed(
        lambda: (
            services.create(
                services.SPONSOR, {"name": _name(), "tier_id": tier, **fields}, actor=_actor(admin), **_meta()
            ).pk
        )
    )


def make_faq(admin: int) -> int:
    return committed(
        lambda: (
            services.create(
                services.FAQ,
                {"question": _name("Race Q") + "?", "answer": "A.", "keywords": ["k"]},
                actor=_actor(admin),
                **_meta(),
            ).pk
        )
    )


def ready_event(admin: int, slug: str) -> int:
    """A PUBLISHED event (a category and a future window are enough for the transition)."""

    def make():
        now = timezone.now()
        category = EventCategory.objects.create(name=_name())
        event = events_service.create_event(
            {
                "title": _name(),
                "slug": slug,
                "category_id": category.pk,
                "registration_opens_at": (now + timedelta(days=1)).isoformat(),
                "registration_closes_at": (now + timedelta(days=10)).isoformat(),
            },
            actor=_actor(admin),
            correlation_id=uuid.uuid4(),
        )
        lifecycle.transition(
            event.pk,
            "PUBLISHED",
            expected_state="DRAFT",
            actor=_actor(admin),
            reason="Race setup",
            correlation_id=uuid.uuid4(),
        )
        return event.pk

    return committed(make)


# --- racing callables -----------------------------------------------------------------------------


def edit_faq(admin: int, pk: int, version: int, **fields):
    return lambda: (
        services.update(services.FAQ, pk, fields, version=version, actor=_actor(admin), **_meta()).version
    )


def create_sponsor(admin: int, tier: int):
    return lambda: (
        services.create(
            services.SPONSOR, {"name": _name(), "tier_id": tier}, actor=_actor(admin), **_meta()
        ).pk
    )


def delete_tier(admin: int, pk: int):
    return lambda: services.delete(
        services.TIER, pk, version=1, reason="Race", actor=_actor(admin), **_meta()
    )


def upload_logo(admin: int, pk: int, version: int):
    return lambda: (
        services.set_image(
            services.SPONSOR, pk, png_plain(), version=version, actor=_actor(admin), **_meta()
        ).version
    )


def delete_sponsor(admin: int, pk: int, version: int):
    return lambda: services.delete(
        services.SPONSOR, pk, version=version, reason="Race", actor=_actor(admin), **_meta()
    )


def create_faq(admin: int, question: str):
    return lambda: (
        services.create(
            services.FAQ,
            {"question": question, "answer": "A.", "keywords": ["k"]},
            actor=_actor(admin),
            **_meta(),
        ).pk
    )


def create_speaker(admin: int, event: int):
    return lambda: (
        services.create(
            services.SPEAKER,
            {"kind": "SPEAKER", "name": _name(), "event_id": event},
            actor=_actor(admin),
            **_meta(),
        ).pk
    )


def change_slug(admin: int, pk: int, version: int, slug: str):
    return lambda: (
        events_service.update_event(
            pk,
            {"slug": slug},
            version=version,
            confirm_slug_change=True,
            reason="Race: rebrand",
            actor=_actor(admin),
            correlation_id=uuid.uuid4(),
        ).slug
    )


def move_sponsor(admin: int, pk: int, tier: int):
    return lambda: (
        services.update(
            services.SPONSOR, pk, {"tier_id": tier}, version=1, actor=_actor(admin), **_meta()
        ).version
    )


# --- observing ------------------------------------------------------------------------------------


def count(observer, table: str, where: str = "TRUE", params=()) -> int:
    return observer.execute(f"SELECT count(*) FROM {table} WHERE {where}", params).fetchone()[0]


def audit_count(observer, action: str, target_id: int, operation: str) -> int:
    return observer.execute(
        "SELECT count(*) FROM audit_auditlog"
        " WHERE action = %s AND target_id = %s AND metadata->>'operation' = %s",
        [action, str(target_id), operation],
    ).fetchone()[0]


# --- 1. two edits of one FAQ entry ----------------------------------------------------------------


def test_two_edits_of_one_faq_entry_at_the_same_version_give_one_200_one_409_and_one_audit_row(
    monkeypatch, observer
):
    """CS-17, R2. `first` is paused holding the entry `FOR NO KEY UPDATE`; `second` waits on it, then reads
    version 2 and is refused. Mutation caught: remove the version check (two 200s and two audit rows)."""
    one, two = active_admin(), active_admin()
    pk = make_faq(one)
    results = pause_race(
        monkeypatch,
        observer,
        edit_faq(one, pk, 1, answer="First."),
        edit_faq(two, pk, 1, answer="Second."),
        owner=content_locks,
        name="after_owner_locked",
    )
    assert results["first"] == ("ok", 2)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["second_errors"] == {"version": "The current version is 2."}
    assert observer.execute(
        "SELECT answer, version FROM content_faqentry WHERE id = %s", [pk]
    ).fetchone() == (
        "First.",
        2,
    )
    assert audit_count(observer, "content.faq_changed", pk, "update") == 1


# --- 2. a tier delete against a sponsor create ----------------------------------------------------


def test_a_tier_delete_first_makes_the_waiting_sponsor_create_a_400_on_tier_id(monkeypatch, observer):
    """G6a: the delete holds the tier `FOR UPDATE`; the create needs it `FOR SHARE` and waits. Afterwards the
    tier is gone, so the create is refused, with no 500 and no dangling key. Mutation caught: no tier lock on
    the create (the sponsor would be inserted against a tier that is being deleted)."""
    admin = active_admin()
    tier = make_tier(admin)
    results = pause_race(
        monkeypatch,
        observer,
        delete_tier(admin, tier),
        create_sponsor(admin, tier),
        owner=content_locks,
        name="after_tier_locked",
    )
    assert results["first"] == ("ok", None)
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"tier_id": "There is no such tier."}
    assert count(observer, "content_sponsortier", "id = %s", [tier]) == 0
    assert count(observer, "content_sponsor") == 0


def test_a_sponsor_create_first_makes_the_waiting_tier_delete_a_400_on_tier(monkeypatch, observer):
    """The create holds the tier `FOR SHARE`; the delete needs `FOR UPDATE`, waits, then counts the new
    sponsor and refuses. Mutation caught: count the sponsors before the lock (the tier would be deleted under
    its sponsor)."""
    admin = active_admin()
    tier = make_tier(admin)
    results = pause_race(
        monkeypatch,
        observer,
        create_sponsor(admin, tier),
        delete_tier(admin, tier),
        owner=content_locks,
        name="after_tier_locked",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"tier": "Move or delete its 1 sponsor first."}
    assert count(observer, "content_sponsortier", "id = %s", [tier]) == 1
    assert count(observer, "content_sponsor", "tier_id = %s", [tier]) == 1


# --- 3. two logo uploads --------------------------------------------------------------------------


def test_two_logo_uploads_at_the_same_version_give_one_200_one_409_and_exactly_one_image(
    monkeypatch, observer
):
    """CS-2, R2. With the owner lock the loser waits, then reads version 2 and the request gets a 409.
    Mutation caught: remove the owner lock (both pass the version check at version 1, and the loser's insert
    fails on `content_image_sponsor_key` as an unmapped IntegrityError, which a request answers as a 500) or
    the version check (two uploads)."""
    one, two = active_admin(), active_admin()
    sponsor = make_sponsor(one, make_tier(one))
    results = pause_race(
        monkeypatch,
        observer,
        upload_logo(one, sponsor, 1),
        upload_logo(two, sponsor, 1),
        owner=content_locks,
        name="after_owner_locked",
    )
    assert results["first"] == ("ok", 2)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert count(observer, "content_contentimage", "sponsor_id = %s", [sponsor]) == 1
    assert observer.execute("SELECT version FROM content_sponsor WHERE id = %s", [sponsor]).fetchone()[0] == 2


# --- 4. a sponsor delete against a logo upload ----------------------------------------------------


def test_an_upload_first_leaves_the_sponsor_and_its_logo_and_the_stale_delete_then_removes_both(
    monkeypatch, observer
):
    """The upload bumps the version, so the delete that read version 1 is stale (409) and nothing is lost; a
    delete at the new version removes the sponsor and its image together. Mutation caught: an image row left
    without its owner."""
    admin = active_admin()
    sponsor = make_sponsor(admin, make_tier(admin))
    results = pause_race(
        monkeypatch,
        observer,
        upload_logo(admin, sponsor, 1),
        delete_sponsor(admin, sponsor, 1),
        owner=content_locks,
        name="after_owner_locked",
    )
    assert results["first"] == ("ok", 2)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert count(observer, "content_sponsor", "id = %s", [sponsor]) == 1
    assert count(observer, "content_contentimage", "sponsor_id = %s", [sponsor]) == 1
    committed(delete_sponsor(admin, sponsor, 2))
    assert count(observer, "content_sponsor", "id = %s", [sponsor]) == 0
    assert count(observer, "content_contentimage") == 0


def test_a_delete_first_makes_the_waiting_upload_a_404_and_leaves_no_orphan_image(monkeypatch, observer):
    """The delete holds the owner `FOR UPDATE`; the upload waits and then finds no sponsor. Mutation caught:
    insert the image before locking the owner (an image for a vanished sponsor, or a 500 on the key)."""
    admin = active_admin()
    sponsor = make_sponsor(admin, make_tier(admin))
    results = pause_race(
        monkeypatch,
        observer,
        delete_sponsor(admin, sponsor, 1),
        upload_logo(admin, sponsor, 1),
        owner=content_locks,
        name="after_owner_locked",
    )
    assert results["first"] == ("ok", None)
    assert results["second"] == ("refused", 404, "NOT_FOUND")
    assert count(observer, "content_sponsor", "id = %s", [sponsor]) == 0
    assert count(observer, "content_contentimage") == 0


# --- 5. a content write against the actor's suspension --------------------------------------------


def test_a_suspension_first_refuses_the_content_write_and_writes_nothing(monkeypatch, observer):
    """CS-18: the actor is re-read under `FOR SHARE` after the suspension released its row. Mutation caught:
    trust the Admin loaded at the start of the request (a suspended Admin's write would be stored)."""
    actor, other = active_admin(), active_admin()
    question = _name("Race Q") + "?"
    results = pause_race(
        monkeypatch,
        observer,
        suspend(actor, other),
        create_faq(actor, question),
        owner=passwords,
        name="revoke_issued_credentials",
        before=True,  # paused while it holds the Admin's row, before it changes anything
    )
    assert results["first"] == ("ok", actor)
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert Account.objects.get(pk=actor).state == AccountState.SUSPENDED
    assert count(observer, "content_faqentry", "question = %s", [question]) == 0


def test_a_content_write_first_completes_and_the_waiting_suspension_then_completes_with_no_deadlock(
    monkeypatch, observer
):
    """`first` is paused after its audit record, holding the Admin's row `FOR SHARE`; the suspension waits for
    it, then both finish. Mutation caught: a write that takes a stronger lock on the actor than the suspension
    can wait out (a deadlock), or one that is lost."""
    actor, other = active_admin(), active_admin()
    question = _name("Race Q") + "?"
    results = pause_race(
        monkeypatch,
        observer,
        create_faq(actor, question),
        suspend(actor, other),
        owner=audit,
        name="record",
    )
    assert results["first"][0] == "ok" and results["second"] == ("ok", actor)
    assert Account.objects.get(pk=actor).state == AccountState.SUSPENDED
    assert count(observer, "content_faqentry", "question = %s", [question]) == 1


# --- 6. a speaker linked to an event against a confirmed slug change ------------------------------


def test_a_speaker_create_against_a_confirmed_slug_change_on_its_event_both_complete(monkeypatch, observer):
    """R3. The speaker's foreign key to the event is deferred, so it takes no lock until commit: the slug
    change (`FOR UPDATE` on the event) finishes while the speaker transaction is paused, and the speaker's
    commit then succeeds. Mutation caught: an event lock taken by the speaker write at insert time (the slug
    change would wait behind it, and a lock-order cycle would be possible)."""
    admin, other = active_admin(), active_admin()
    event = ready_event(admin, f"race-{uuid.uuid4().hex[:8]}")
    new_slug = f"race-renamed-{uuid.uuid4().hex[:8]}"
    version = RegisterableEvent.objects.get(pk=event).version
    results = pause_race(
        monkeypatch,
        observer,
        create_speaker(admin, event),
        change_slug(other, event, version, new_slug),
        owner=audit,
        name="record",
        second_blocks=False,  # the slug change must finish on its own while the speaker write is paused
    )
    assert results["first"][0] == "ok" and results["second"] == ("ok", new_slug)
    assert count(observer, "content_speaker", "event_id = %s", [event]) == 1
    assert (
        observer.execute("SELECT slug FROM events_registerableevent WHERE id = %s", [event]).fetchone()[0]
        == new_slug
    )


def test_a_slug_change_first_makes_the_speaker_commit_wait_and_then_both_complete(monkeypatch, observer):
    """The slug change holds the event `FOR UPDATE`; the speaker write inserts, then waits at COMMIT (its
    deferred foreign-key check needs `KEY SHARE` on the event). After the release both are committed, with no
    deadlock."""
    admin, other = active_admin(), active_admin()
    event = ready_event(admin, f"race-{uuid.uuid4().hex[:8]}")
    new_slug = f"race-renamed-{uuid.uuid4().hex[:8]}"
    version = RegisterableEvent.objects.get(pk=event).version
    results = pause_race(
        monkeypatch,
        observer,
        change_slug(other, event, version, new_slug),
        create_speaker(admin, event),
        owner=event_locks,
        name="lock_event",
    )
    assert results["first"] == ("ok", new_slug) and results["second"][0] == "ok"
    assert count(observer, "content_speaker", "event_id = %s", [event]) == 1


# --- 7. the public sponsors body is one committed state -------------------------------------------


def test_the_sponsors_body_is_one_committed_state_while_a_sponsor_moves_tier(monkeypatch, observer):
    """TD-42 race 13 pattern. The request is paused between its tier read and its sponsor read; another Admin
    moves the sponsor to a second tier and commits. The body still shows the state the request began in (the
    sponsor under the first tier, the second tier absent), and a request made afterwards shows the new state.

    Mutation caught: remove `read_snapshot` from the public JSON helper (the sponsor read would see the move
    and the body would mix the two states)."""
    admin = active_admin()
    first_tier, second_tier = make_tier(admin, display_order=1), make_tier(admin, display_order=2)
    sponsor = make_sponsor(admin, first_tier, is_active=True)
    names = dict(observer.execute("SELECT id, name FROM content_sponsortier").fetchall())

    results = pause_race(
        monkeypatch,
        observer,
        lambda: Client().get("/api/sponsors").json(),
        move_sponsor(admin, sponsor, second_tier),
        owner=public,
        name="after_tiers_read",
        second_blocks=False,  # the move must finish on its own while the read is paused
    )
    assert results["second"] == ("ok", 2)
    body = results["first"][1]
    assert [t["name"] for t in body["tiers"]] == [names[first_tier]]
    assert len(body["tiers"][0]["sponsors"]) == 1
    later = Client().get("/api/sponsors").json()
    assert [t["name"] for t in later["tiers"]] == [names[second_tier]]
