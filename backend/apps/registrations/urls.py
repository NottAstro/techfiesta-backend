"""Registration routes (slice 4.6a1, plan section 9): participant routes, plus two staff reads under
`/api/admin/` (4.6a2). The ref converters admit only a well-formed `OR-` or `RG-` reference, so any other
path under `/api/orders/` or `/api/registrations/` is the catch-all's 404 (and `%00` never reaches a view)."""

from django.urls import path, register_converter

from . import views


class OrderRefConverter:
    regex = r"OR-[0-9A-HJKMNP-TV-Z]{8}"

    def to_python(self, value: str) -> str:
        return value

    def to_url(self, value: str) -> str:
        return value


class RegistrationRefConverter(OrderRefConverter):
    regex = r"RG-[0-9A-HJKMNP-TV-Z]{8}"


register_converter(OrderRefConverter, "orref")


class TeamRefConverter(OrderRefConverter):
    regex = r"TM-[0-9A-HJKMNP-TV-Z]{8}"


class MembershipRefConverter(OrderRefConverter):
    regex = r"IV-[0-9A-HJKMNP-TV-Z]{8}"


register_converter(RegistrationRefConverter, "rgref")
register_converter(TeamRefConverter, "tmref")
register_converter(MembershipRefConverter, "ivref")

urlpatterns = [
    path("registrations/validate", views.ValidateView.as_view(), name="registrations-validate"),
    path("registrations", views.RegistrationsView.as_view(), name="registrations"),
    path("registrations/<rgref:ref>", views.RegistrationView.as_view(), name="registration"),
    path("orders", views.OrdersView.as_view(), name="orders"),
    path("orders/<orref:ref>", views.OrderView.as_view(), name="order"),
    # 4.6c1 (plan section 8): teams, the member lookup and invitations.
    path("teams/lookup", views.TeamLookupView.as_view(), name="teams-lookup"),
    path("teams/<tmref:ref>", views.TeamView.as_view(), name="team"),
    path("teams/<tmref:ref>/members", views.TeamMembersView.as_view(), name="team-members"),
    path("teams/<tmref:ref>/members/<ivref:member>", views.TeamMemberView.as_view(), name="team-member"),
    path("invitations", views.InvitationsView.as_view(), name="invitations"),
    path("invitations/<ivref:ref>/accept", views.InvitationAcceptView.as_view(), name="invitation-accept"),
    path("invitations/<ivref:ref>/decline", views.InvitationDeclineView.as_view(), name="invitation-decline"),
    # 4.6a2 (plan 22): staff reads, VIEW_EVENTS plus the events scope; no write.
    path(
        "admin/events/<int:pk>/registrations",
        views.StaffEventRegistrationsView.as_view(),
        name="admin-event-registrations",
    ),
    path("admin/registrations/<rgref:ref>", views.StaffRegistrationView.as_view(), name="admin-registration"),
    # 4.6d1 (RL-9, RL-16): an Admin cancels one registration; no participant route cancels anything.
    path(
        "admin/registrations/<rgref:ref>/cancel",
        views.StaffRegistrationCancelView.as_view(),
        name="admin-registration-cancel",
    ),
    # 4.6d2 (RL-12..RL-14): Admin whole-team cancel, member removal, leadership transfer.
    path("admin/teams/<tmref:ref>/cancel", views.StaffTeamCancelView.as_view(), name="admin-team-cancel"),
    path(
        "admin/teams/<tmref:ref>/members/<ivref:member>/remove",
        views.StaffTeamMemberRemoveView.as_view(),
        name="admin-team-member-remove",
    ),
    path("admin/teams/<tmref:ref>/leader", views.StaffTeamLeaderView.as_view(), name="admin-team-leader"),
]
