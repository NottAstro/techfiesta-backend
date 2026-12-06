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

    def get_by_natural_key(self, username):
        # Email uniqueness is case-insensitive (Phase 1 assumption A3), so lookups are too.
        return self.get(email__iexact=username)
