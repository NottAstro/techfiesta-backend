"""One permission class for every analytics route (AN-5; ED-35, ED-C16): `VIEW_ANALYTICS`, Admin only.

The two record listings (FR-ANL-3) need the capability that already covers the records as well, so widening
`VIEW_ANALYTICS` to a scoped role would not on its own open them."""

from apps.access.capabilities import Capability
from apps.access.permissions import requires


def covering(capability: Capability):
    """The capability of the module that owns a listing's records."""
    return requires(capability, "You may not read these records.")


CanViewAnalytics = requires(Capability.VIEW_ANALYTICS, "Only an Admin may view analytics.")
CanViewCoinLedger = requires(Capability.VIEW_COIN_LEDGER, "You may not read the coin ledger.")
CanManageInventory = requires(Capability.MANAGE_INVENTORY, "You may not read redemption records.")
