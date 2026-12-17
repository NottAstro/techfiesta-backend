"""The top-up emails (TU-17; FR-TOP-12, 22; FR-CNT-13, 14, 15; ET-1, ET-17).

First, "Top-up confirmed, with terms".

The template is defined and registered here, from `TopupsConfig.ready()`, so `notifications/templates.py`
gains only the enum member and the FR-CNT-13 row mapping. The row is queued by `queue_email` inside the credit
transaction (`payable.on_success`), and the record keeps `confirmation_email_id`; the providers below read the
record by that column. One email per top-up, which is also this flow's payment confirmation.

Every disclosure statement has its own placeholder: `rendering.clean_value` turns a newline into a space, so a
statement cannot carry the line break between two of them. The expiry statement is rendered from the
setting at SEND time, as the plan says (TU-17); the API terms show the expiry the participant saw.

Second, "top-up not credited" (ED-C10): a paid top-up that ends uncredited, because coin spending closed or
because the capture came after the top-up had closed (`payable.tell_not_credited`, once per top-up). It is
queued with the top-up's own `correlation_id`, which is how its provider finds the record. The
refund it announces is made outside this system; nothing here refunds.
"""

from __future__ import annotations

from apps.notifications import templates
from apps.notifications.templates import GREETING, NAME, Kind, Placeholder, RenderContext, TemplateSpec

from . import terms
from .constants import PAISE_PER_RUPEE
from .models import TopUp
from .selectors import current_coin_expiry

KEY = "topup_confirmed"
NOT_CREDITED_KEY = "topup_not_credited"

NOT_CREDITED_BODY = (
    "{{ greeting }}\n\n"
    "We received your payment of {{ amount_paid }} for top-up {{ topup_id }}, but the coins could not be "
    "credited because coin spending has closed or the top-up had already closed.\n\n"
    "The organisers will arrange a refund outside this system. You do not need to pay again.\n"
)

BODY = (
    "{{ greeting }}\n\n"
    "Your top-up {{ topup_id }} is confirmed.\n\n"
    "Amount paid: {{ amount_paid }}\n"
    "Coins credited: {{ coins_credited }}\n"
    "Rate applied: {{ rate }}\n"
    "Transaction ID: {{ transaction_id }}\n\n"
    "Please note:\n"
    "{{ expiry_terms }}\n"
    "{{ refund_terms }}\n"
    "{{ conversion_terms }}\n"
    "{{ availability_terms }}\n"
)


def _topup(ctx: RenderContext) -> TopUp:
    return ctx.once(  # type: ignore[return-value]
        "topup", lambda: TopUp.objects.get(confirmation_email_id=ctx.row.pk)
    )


def _transaction_id(ctx: RenderContext) -> str:
    from .selectors import entry_ref

    return entry_ref(_topup(ctx).credit_entry_id) or ""


def _required(name: str, description: str, sample: str, *, numeric: bool = False) -> Placeholder:
    return Placeholder(name, description, sample, required=True, numeric=numeric)


def _uncredited(ctx: RenderContext) -> TopUp:
    return ctx.once(  # type: ignore[return-value]
        "topup",
        lambda: TopUp.objects.get(payer_id=ctx.row.account_id, correlation_id=ctx.row.correlation_id),
    )


def register() -> None:
    _register_not_credited()
    if KEY in templates.REGISTRY:  # `ready()` runs once per process; a second call is a no-op
        return
    templates.register(
        TemplateSpec(
            key=KEY,
            label="Top-up confirmed",
            trigger="Top-up confirmed, with terms (FR-CNT-13; FR-TOP-12, FR-TOP-22)",
            kind=Kind.NOTICE,
            placeholders=(
                GREETING,
                NAME,
                _required("topup_id", "The top-up's reference.", "TU-SAMPLE01", numeric=True),
                _required("amount_paid", "The amount paid.", "Rs 500", numeric=True),
                _required("coins_credited", "The coins credited.", "5000", numeric=True),
                _required("rate", "The rate applied: coins per rupee.", "1 rupee = 10 coins", numeric=True),
                _required("transaction_id", "The coin transaction's ID.", "TX-SAMPLE01", numeric=True),
                _required(
                    "expiry_terms",
                    "The coin expiry statement, from the setting at send time.",
                    "Coins are valid until 01 Feb 2027, 23:59 IST and have no value after that.",
                    numeric=True,
                ),
                _required("refund_terms", "The no-refund statement.", terms.REFUND),
                _required("conversion_terms", "The no-conversion statement.", terms.CONVERSION),
                _required("availability_terms", "The availability statement.", terms.AVAILABILITY),
            ),
            subject="Techfiesta '26: your coin top-up is confirmed",
            body=BODY,
            providers={
                **templates.COMMON,
                "topup_id": lambda ctx: _topup(ctx).ref,
                "amount_paid": lambda ctx: f"Rs {_topup(ctx).amount_paise // PAISE_PER_RUPEE}",
                "coins_credited": lambda ctx: str(_topup(ctx).coins),
                "rate": lambda ctx: f"1 rupee = {_topup(ctx).rate_coins_per_rupee} coins",
                "transaction_id": _transaction_id,
                "expiry_terms": lambda ctx: terms.expiry_statement(current_coin_expiry()),
                "refund_terms": lambda ctx: terms.REFUND,
                "conversion_terms": lambda ctx: terms.CONVERSION,
                "availability_terms": lambda ctx: terms.AVAILABILITY,
            },
        )
    )


def _register_not_credited() -> None:
    if NOT_CREDITED_KEY in templates.REGISTRY:
        return
    templates.register(
        TemplateSpec(
            key=NOT_CREDITED_KEY,
            label="Top-up not credited",
            trigger="Top-up paid but not credited (ED-C10; FR-TOP-12)",
            kind=Kind.NOTICE,
            placeholders=(
                GREETING,
                NAME,
                _required("topup_id", "The top-up's reference.", "TU-SAMPLE01", numeric=True),
                _required("amount_paid", "The amount paid.", "Rs 500", numeric=True),
            ),
            subject="Techfiesta '26: your coin top-up could not be credited",
            body=NOT_CREDITED_BODY,
            providers={
                **templates.COMMON,
                "topup_id": lambda ctx: _uncredited(ctx).ref,
                "amount_paid": lambda ctx: f"Rs {_uncredited(ctx).amount_paise // PAISE_PER_RUPEE}",
            },
        )
    )
