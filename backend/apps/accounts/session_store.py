"""The account-bound database session engine (NFR-SEC-2, NFR-SEC-2a, NFR-SEC-3; TB-10, TB-51).

`SESSION_ENGINE = "apps.accounts.session_store"`. It is Django's database engine, adapted so that every stored
session belongs to an account (SD-16), following the documented pattern for extending database-backed engines
(`get_model_class()` and `create_model_instance()`). Three behaviours of Django 5.2 shape it:

- `django.contrib.auth.login()` rotates the key (`cycle_key()` → `create()`) *before* it writes the account id
  into the session. An anonymous session therefore only ever holds its key in memory; the row is inserted on
  the first save that carries an authenticated account (SD-24). Saving session data with no account is refused
  as an error, and `create()` retries a bounded number of times instead of Django's endless loop.
- A session loaded from the database is only ever *updated*, by the one conditional, forward-only statement
  `update_live_session` (SD-32), which also records activity. If the row was deleted meanwhile (logout or
  server-side invalidation) or the session had expired, no row matches and the save fails (`UpdateError`,
  which Django turns into `SessionInterrupted`) rather than re-creating or extending it (NFR-SEC-2a).
- `created_at`, `account` and `kind` are written once, at insert, and never rewritten.

Expiry slides (SD-23): every write sets `last_activity_at` to the request's instant and `expire_date` to that
same instant plus the session kind's inactivity timeout from `PlatformSettings`, so the two always agree.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.backends.base import CreateError, UpdateError
from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore
from django.core.exceptions import SuspiciousOperation
from django.db import DatabaseError, IntegrityError, router, transaction
from django.db.models import DateTimeField, DurationField, ExpressionWrapper, F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

MAX_CREATE_ATTEMPTS = 5


class AnonymousSessionError(RuntimeError):
    """Session data was about to be stored with no authenticated account (SD-24)."""


def session_kind_for(account) -> str:
    from .models import Role, SessionKind

    return SessionKind.PARTICIPANT if account.role == Role.PARTICIPANT else SessionKind.STAFF


def inactivity_timeout(kind: str) -> timedelta:
    """The Admin-configurable inactivity timeout for a session kind (NFR-SEC-2, NFR-SEC-3; TB-54)."""
    from apps.festival.models import PlatformSettings

    from .models import SessionKind

    current = PlatformSettings.objects.only(
        "session_inactivity_staff_minutes", "session_inactivity_participant_minutes"
    ).get(pk=1)
    minutes = (
        current.session_inactivity_participant_minutes
        if kind == SessionKind.PARTICIPANT
        else current.session_inactivity_staff_minutes
    )
    return timedelta(minutes=minutes)


def update_live_session(session_key: str, *, now, timeout: timedelta, **changes) -> bool:
    """The one way an existing session row is ever written (SD-23, SD-32): conditional and forward-only.

        UPDATE accounts_accountsession
           SET last_activity_at = GREATEST(last_activity_at, now),
               expire_date      = GREATEST(last_activity_at, now) + timeout,
               <changes, e.g. session_data>
         WHERE session_key = key
           AND expire_date > now                    -- not past its recorded expiry
           AND last_activity_at > now - timeout     -- not idle for the full timeout at `now`

    `now` is the request's arrival time (server-side). Live iff `now - last_activity_at < timeout`. GREATEST
    keeps a newer instant written by a concurrent request, so `last_activity_at` never moves backwards, and
    both columns come from the same pre-update values, so `expire_date` stays `last_activity_at + timeout`.
    An UPDATE cannot create a row, and an expired session matches no row, so nothing is ever revived.
    PostgreSQL re-checks the WHERE clause against the newest committed row after any lock wait. Returns
    whether the (live) row was updated.
    """
    from .models import AccountSession

    latest = Greatest(F("last_activity_at"), Value(now, output_field=DateTimeField()))
    updated = AccountSession.objects.filter(
        session_key=session_key,
        expire_date__gt=now,
        last_activity_at__gt=now - timeout,
    ).update(
        last_activity_at=latest,
        expire_date=ExpressionWrapper(
            latest + Value(timeout, output_field=DurationField()), output_field=DateTimeField()
        ),
        **changes,
    )
    return updated == 1


class SessionStore(DatabaseSessionStore):
    def __init__(self, session_key=None):
        super().__init__(session_key)
        self._persisted = False  # True once this key is known to have a row
        self._stored_kind = None  # the kind recorded at insert, for updates
        self.loaded_row = None  # the AccountSession row this store loaded, if any
        self.reference_time = None  # the request's arrival time, set by the activity middleware (SD-32)

    @classmethod
    def get_model_class(cls):
        from .models import AccountSession

        return AccountSession

    @staticmethod
    def _account_id(data) -> str | None:
        return data.get(SESSION_KEY)

    def _get_session_from_db(self):
        # Django's own lookup, except that the expiry cut-off is the request's arrival time when the activity
        # middleware supplies it (SD-32), so a request that arrived before the deadline is judged as of then.
        cutoff = self.reference_time or timezone.now()
        try:
            session = self.model.objects.get(session_key=self.session_key, expire_date__gt=cutoff)
        except (self.model.DoesNotExist, SuspiciousOperation) as exc:
            if isinstance(exc, SuspiciousOperation):
                logging.getLogger(f"django.security.{exc.__class__.__name__}").warning(str(exc))
            self._session_key = None
            session = None
        self._persisted = session is not None
        self._stored_kind = session.kind if session is not None else None
        self.loaded_row = session  # read by the inactivity middleware, so it needs no second query
        return session

    def create(self):
        if self._account_id(self._get_session(no_load=True)) is None:
            # login() rotates the key before naming the account: hold the new key in memory only (SD-24).
            self._session_key = self._get_new_session_key()
            self._persisted = False
            self.modified = True
            return
        for _ in range(MAX_CREATE_ATTEMPTS):
            self._session_key = self._get_new_session_key()
            try:
                self.save(must_create=True)
            except CreateError:
                continue  # key collision: try another key
            self.modified = True
            return
        raise CreateError(f"No unique session key after {MAX_CREATE_ATTEMPTS} attempts.")

    def create_model_instance(self, data):
        """The new row for an insert: account and kind are written once, here, and never rewritten."""
        from .models import Account

        now = timezone.now()
        account = Account.objects.only("pk", "role").get(pk=self._account_id(data))
        kind = session_kind_for(account)
        return self.model(
            session_key=self._get_or_create_session_key(),
            session_data=self.encode(data),
            account_id=account.pk,
            kind=kind,
            last_activity_at=now,
            expire_date=now + inactivity_timeout(kind),  # SD-23: the same instant as last_activity_at
        )

    def _stored_kind_or_lookup(self) -> str:
        if self._stored_kind is None:
            kinds = self.model.objects.values_list("kind", flat=True)
            self._stored_kind = kinds.get(session_key=self.session_key)
        return self._stored_kind

    def save(self, must_create=False):
        data = self._get_session(no_load=must_create)
        if self._account_id(data) is None:
            raise AnonymousSessionError("An anonymous session is never stored (SD-24).")
        if self.session_key is None:
            return self.create()
        if not self._persisted:
            must_create = True  # a key held only in memory gets its row now, never by updating another
        if not must_create:
            # A loaded session is only ever updated, through the same conditional, forward-only statement as
            # activity (SD-32), at the request's arrival time. A deleted or expired session matches no row:
            # never re-created, never extended; Django turns UpdateError into SessionInterrupted (400).
            try:
                live = update_live_session(
                    self.session_key,
                    now=self.reference_time or timezone.now(),
                    timeout=inactivity_timeout(self._stored_kind_or_lookup()),
                    session_data=self.encode(data),
                )
            except (DatabaseError, self.model.DoesNotExist) as exc:
                raise UpdateError from exc
            if not live:
                raise UpdateError
            return
        obj = self.create_model_instance(data)
        using = router.db_for_write(self.model, instance=obj)
        try:
            with transaction.atomic(using=using):
                obj.save(force_insert=True, using=using)
        except IntegrityError as exc:
            raise CreateError from exc
        self._persisted = True
        self._stored_kind = obj.kind

    # The project is synchronous. The async variants would bypass the rules above, so they refuse loudly.
    async def acreate(self):
        raise NotImplementedError("The account-bound session engine is synchronous.")

    async def asave(self, must_create=False):
        raise NotImplementedError("The account-bound session engine is synchronous.")

    async def acreate_model_instance(self, data):
        raise NotImplementedError("The account-bound session engine is synchronous.")
