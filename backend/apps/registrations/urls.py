"""Registration routes (slice 4.6a1, plan section 9). Participant routes only; none is public. The ref
converters admit only a well-formed `OR-` or `RG-` reference, so any other path under `/api/orders/` or
`/api/registrations/` is the catch-all's 404 (and `%00` never reaches a view)."""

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
register_converter(RegistrationRefConverter, "rgref")

urlpatterns = [
    path("registrations/validate", views.ValidateView.as_view(), name="registrations-validate"),
    path("registrations", views.RegistrationsView.as_view(), name="registrations"),
    path("registrations/<rgref:ref>", views.RegistrationView.as_view(), name="registration"),
    path("orders", views.OrdersView.as_view(), name="orders"),
    path("orders/<orref:ref>", views.OrderView.as_view(), name="order"),
]
