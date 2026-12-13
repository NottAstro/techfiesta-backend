# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The two capabilities of this app (RC-5; ED-35: Admin only)."""

from apps.access.capabilities import Capability
from apps.access.permissions import requires

CanManageReconciliation = requires(Capability.MANAGE_RECONCILIATION, "Only an Admin manages reconciliation.")
CanExportFestivalData = requires(Capability.EXPORT_FESTIVAL_DATA, "Only an Admin exports festival data.")
