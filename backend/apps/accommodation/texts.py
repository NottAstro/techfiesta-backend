"""The fixed notices of the accommodation form (FR-ACM-12c, FR-ACM-18, NFR-PRIV-2). Versioned constants.

They state only what the SRS states; no institutional policy is invented here. The privacy notice is the
accommodation half of NFR-PRIV-2 and waits for the owner's privacy notice text (draft).
"""

from __future__ import annotations

# 2: the city travelled from is collected (4.13c A3). 3: the owner's approved terms (4.13d).
NOTICE_VERSION = 3

# 4.13d (owner, 17 December 2026): what each applicant is told about money. The portal takes none.
EXTERNAL_FEE_NOTICE = (
    "The portal takes no accommodation payment. Pay the fee in cash to the hostel warden, who decides the "
    "amount. Food (breakfast, lunch and dinner) is included."
)
CAMPUS_FEE_NOTICE = "There is no accommodation fee for NMIMS students from other campuses."

# Owner decisions D7 and F5 (17 December 2026, 22:55), their words. Nothing new is uploaded or stored.
CAMPUS_ENTRY_NOTICE = (
    "Please bring your student ID card and your Aadhaar card (or another government photo ID such as a "
    "driving licence) when you visit. You need them to enter the campus."
)
TERMS_TEXT = (
    "Accommodation is free for NMIMS students from other campuses. External students pay the warden in "
    "cash. Food is included. Your emergency contact and health details are seen only by authorised staff."
)

# FR-ACM-9, NFR-PRIV-1: who sees what is recorded about each person.
PRIVACY_NOTICE = (
    "We record each person's identity, college, mobile number, gender and stay dates to allocate "
    "accommodation. Gender is restricted: only the festival organisers and the hostel warden see it. "
    "Every person you name receives an email about this application."
)


def fee_notice(participant_type: str | None) -> str:
    return CAMPUS_FEE_NOTICE if participant_type == "NMIMS" else EXTERNAL_FEE_NOTICE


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
