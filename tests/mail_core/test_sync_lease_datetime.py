from datetime import datetime, timedelta, timezone
import uuid

import pytest

from mail_core.sync.leases import FencingMismatch, acquire_lease, assert_fencing, reset_leases_for_tests


def test_assert_fencing_accepts_before_expiry_and_rejects_after():
    reset_leases_for_tests()
    account_id = uuid.uuid4()
    start = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)
    handle = acquire_lease(None, account_id=account_id, owner_id="w1", ttl=timedelta(minutes=30), now=start)
    assert_fencing(None, account_id=account_id, fencing_token=handle.fencing_token, now=start)
    with pytest.raises(FencingMismatch):
        assert_fencing(None, account_id=account_id, fencing_token=handle.fencing_token, now=start + timedelta(hours=2))
