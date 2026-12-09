from __future__ import annotations

from django.contrib.auth.base_user import BaseUserManager


class AccountManager(BaseUserManager):
    """Creates accounts.

    There is no superuser concept: §16.2 Account has no is_superuser field, and how the first Admin is created
    is Phase 2 work (TB-52 remains an unapproved proposal). `createsuperuser` is therefore unsupported.
    """

    use_in_migrations = True

    def create_account(self, email: str, password: str | None = None, **fields):
        if not email:
            raise ValueError("An account needs an email address.")
        account = self.model(email=self.normalize_email(email), **fields)
        if password is None:
            account.set_unusable_password()
        else:
            account.set_password(password)
        account.save(using=self._db)
        return account

    def create_staff_account(self, email: str, *, full_name: str, role: str, mobile: str = ""):
        """A staff account as FR-RBAC-14a / 14d and I-13 require (Phase 2 Task 10): `ACTIVE`, `STAFF`,
        `PENDING_PASSWORD_SETUP`, with an unusable password. It cannot authenticate until its setup link is
        used. The security state is set here, at creation, so `passwords.py` stays the only code that changes
        it afterwards (FR-RBAC-14s, AT-ACC-51)."""
        from .models import AccountState, ParticipantType, Role, SecurityState

        if role == Role.PARTICIPANT:
            raise ValueError("Participants sign up; they are never created as staff (FR-RBAC-2).")
        return self.create_account(
            email,
            password=None,
            full_name=full_name,
            role=role,
            participant_type=ParticipantType.STAFF,
            state=AccountState.ACTIVE,
            security_state=SecurityState.PENDING_PASSWORD_SETUP,
            mobile=mobile,
        )

    def get_by_natural_key(self, username):
        # Email uniqueness is case-insensitive (Phase 1 assumption A3), so lookups are too.
        return self.get(email__iexact=username)
