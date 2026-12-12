# ruff: noqa: S314  (the test reads workbooks this code just wrote)
"""TEST-ONLY builders and a workbook reader for the 4.13b warden export tests (absolute imports:
`from tests.accommodation.export_world import ...`).

Applications are CONFIRMED through the real route: a participant initiates a payment and a signed fake-gateway
delivery captures it, so each one has a SUCCESS payment, a `gateway_payment_id` and a group number assigned by
the database trigger. A module that uses `pay` or `confirmed` needs
`pytest.mark.urls("tests.security.probe_urls")`."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import date

from apps.accommodation.models import Application
from apps.payments.models import Payment
from tests.accommodation.world import make_application
from tests.payments.helpers import deliver, new_key, post, signed_in

URL = "/api/admin/accommodation/exports"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
EPOCH = date(1899, 12, 30)


def pay(application: Application) -> Payment:
    """Initiate and capture the application's payment; with review off this confirms it."""
    client = signed_in(application.applicant)
    response = post(
        client,
        "/api/payments/initiate",
        {"target_type": "ACCOMMODATION_APPLICATION", "target_id": application.ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert response.status_code == 201, response.content
    payment = Payment.objects.get(ref=response.json()["payment"]["id"])
    assert deliver(payment).status_code == 200
    return payment


def confirmed(applicant, others=(), **fields) -> Application:
    row = make_application(applicant, tuple(others), **fields)
    pay(row)
    row = Application.objects.get(pk=row.pk)
    assert row.state == "CONFIRMED" and row.group_no is not None
    return row


def serial(day: date) -> int:
    return (day - EPOCH).days


def parts(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


def workbook(content: bytes) -> dict[str, list[list]]:
    """Sheet name -> rows of `(value, style)`; text is a str, a number is a float, a blank is None."""
    files = parts(content)
    book = ET.fromstring(files["xl/workbook.xml"])
    names = [s.get("name") for s in book.find("m:sheets", NS)]
    out: dict[str, list[list]] = {}
    for index, name in enumerate(names, start=1):
        sheet = ET.fromstring(files[f"xl/worksheets/sheet{index}.xml"])
        rows = []
        for row in sheet.find("m:sheetData", NS):
            cells: dict[int, tuple] = {}
            for cell in row:
                letters = "".join(ch for ch in cell.get("r") if ch.isalpha())
                col = 0
                for ch in letters:
                    col = col * 26 + ord(ch) - 64
                if cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(f"{{{NS['m']}}}t"))
                else:
                    value = float(cell.find("m:v", NS).text)
                cells[col - 1] = (value, int(cell.get("s", "0")))
            width = max(cells) + 1 if cells else 0
            rows.append([cells.get(i, (None, 0)) for i in range(width)])
        out[name] = rows
    return out


def values(rows: list[list]) -> list[list]:
    """Just the values of `workbook` rows, padded to the header's width."""
    width = len(rows[0])
    return [[cell[0] for cell in row] + [None] * (width - len(row)) for row in rows]
