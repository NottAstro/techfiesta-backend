"""Which unique constraint an `IntegrityError` violated (R7, Milestone A).

Creation paths turn a concurrent duplicate into a field error. They map by constraint name, never by message
text, and re-raise anything else so an unrelated database fault is not reported as a taken email.
"""

from __future__ import annotations

from django.db import IntegrityError

EMAIL_CONSTRAINTS = frozenset({"accounts_account_email_key", "accounts_account_email_ci_unique"})
SAP_CONSTRAINTS = frozenset({"accounts_account_sap_id_key"})
# A repeated issued temporary-password value (FR-RBAC-14f).
TOKEN_HASH_CONSTRAINT = "accounts_credentialsetuptoken_token_hash_key"  # noqa: S105  (a constraint name)


def constraint_name(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)


def violated_fields(exc: IntegrityError) -> set[str]:
    """`{"email"}`, `{"sap"}` or an empty set when the constraint is neither."""
    name = constraint_name(exc)
    fields = set()
    if name in EMAIL_CONSTRAINTS:
        fields.add("email")
    if name in SAP_CONSTRAINTS:
        fields.add("sap")
    return fields


def is_setup_token_hash_collision(exc: IntegrityError) -> bool:
    return constraint_name(exc) == TOKEN_HASH_CONSTRAINT
