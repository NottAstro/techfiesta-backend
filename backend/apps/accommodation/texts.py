"""The fixed notices of the accommodation form (FR-ACM-12c, FR-ACM-18, NFR-PRIV-2). Versioned constants.

They state only what the SRS states; no institutional policy is invented here. The privacy notice is the
accommodation half of NFR-PRIV-2 and waits for the owner's privacy notice text (draft).
"""

from __future__ import annotations

NOTICE_VERSION = 2  # 2: the city travelled from is collected (4.13c A3)

# FR-ACM-12c: "the charge covers the configured period in full and is not pro-rated".
FLAT_CHARGE_NOTICE = (
    "The charge covers the whole covered period in full and is not pro-rated: staying fewer of the covered "
    "nights does not reduce it."
)
# FR-ACM-18. This text is the only place the word is allowed to appear (a wording test enforces it): every
# email, rejection reason and rejection screen is checked against `wording.money_back_wording` (FR-ACM-19).
NON_REFUNDABLE_NOTICE = "Accommodation payments are non-refundable."
# FR-ACM-9, NFR-PRIV-1: who sees what is recorded about each person.
PRIVACY_NOTICE = (
    "We record each person's identity, college, mobile number, gender and stay dates to allocate "
    "accommodation. Gender is restricted: only the festival organisers and the hostel warden see it. "
    "Every person you name receives an email about this application."
)

# ED-33 (owner ACC-2): the purpose disclosure shown with the welfare fields, versioned with the accepted
# terms. It describes what the system does; the institution's own approval is a launch gate, not text.
WELFARE_NOTICE_VERSION = NOTICE_VERSION  # one accepted version covers the privacy and the purpose notice
WELFARE_PURPOSE_NOTICE = (
    "Medical information, accessibility requirements, an emergency contact and the city travelled from are "
    "collected for each person named, for accommodation and safety only. Only the festival "
    "organisers can read them, every reading is "
    "recorded, and they are deleted after the retention period the organisers set. They are never shown on a "
    "profile or sent by email."
)
WELFARE_ATTESTATION = (
    "I confirm that each person named has agreed that these details may be shared for accommodation and "
    "safety only."
)
