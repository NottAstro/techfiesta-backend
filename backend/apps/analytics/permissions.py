"""One permission class for every analytics route (AN-5; ED-35, ED-C16): `VIEW_ANALYTICS`, Admin only."""

from apps.access.capabilities import Capability
from apps.access.permissions import requires

CanViewAnalytics = requires(Capability.VIEW_ANALYTICS, "Only an Admin may view analytics.")
