"""Stack capabilities the SRS requires of the platform (NFR-SYS-1)."""

from __future__ import annotations

import psycopg
import pytest
from django.db import connection, transaction

from apps.accounts.models import Account, AccountState, ParticipantType, Role


@pytest.mark.django_db(transaction=True)
@pytest.mark.srs("NFR-SYS-1", scope="infrastructure")
def test_row_level_lock_blocks_a_concurrent_transaction():
    account = Account.objects.create_account(
        "lock@example.com",
        full_name="Lock Probe",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.NMIMS,
        state=AccountState.PENDING_OTP,
    )
    db = connection.settings_dict
    with transaction.atomic():
        Account.objects.select_for_update().get(pk=account.pk)
        with (
            psycopg.connect(
                host=db["HOST"], port=db["PORT"], dbname=db["NAME"], user=db["USER"], password=db["PASSWORD"]
            ) as other,
            pytest.raises(psycopg.errors.LockNotAvailable),
        ):
            other.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE NOWAIT", [account.pk])
