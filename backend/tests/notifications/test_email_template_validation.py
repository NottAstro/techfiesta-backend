# ruff: noqa: S101  (test assertions)
"""The rules a template text must pass (4.7a plan §8, ET-3, ET-6, ET-7, ET-8; review M-1, L-3).

Pure checks: `rendering.validate` reads no value and no database. One negative per rule, each asserting its
specific message, so removing a rule fails its own test; each guard also has a positive control.
"""

from __future__ import annotations

import dataclasses

import pytest

from apps.notifications import rendering
from apps.notifications.templates import REGISTRY, Kind

OTP = REGISTRY["signup_otp"]
LINK = REGISTRY["staff_setup_link"]
ALARM = REGISTRY["password_changed"]
NOTICE = REGISTRY["external_approved"]
REJECT = REGISTRY["external_rejected"]


def check(spec, subject: str | None = None, body: str | None = None) -> dict[str, str]:
    return rendering.validate(
        spec, spec.subject if subject is None else subject, spec.body if body is None else body
    )


def refused(spec, field: str, message: str, *, subject: str | None = None, body: str | None = None) -> None:
    errors = check(spec, subject, body)
    assert message in errors.get(field, ""), errors


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
@pytest.mark.parametrize("key", list(REGISTRY))
def test_every_built_in_text_passes_its_own_validation(key):
    """The fallback (ET-13) and the editor's starting text must be valid. Mutation caught: a rule that
    refuses a built-in, or a built-in edited into breaking a rule."""
    assert check(REGISTRY[key]) == {}


@pytest.mark.parametrize("key", list(REGISTRY))
def test_every_placeholder_has_a_provider_and_every_credential_is_guarded(key):
    """Implementation review H L-7: a placeholder with no provider passes validation, then every send fails
    with a KeyError until the email is FAILED. A credential must be a number (the code, kept apart from other
    digits) or stand alone on its line (the link). Mutation caught: a placeholder registered without its
    provider, or a credential with neither guard."""
    spec = REGISTRY[key]
    assert set(spec.providers) == set(spec.names)
    for placeholder in spec.placeholders:
        if placeholder.credential:
            assert placeholder.numeric != placeholder.alone_on_line, placeholder.name


def test_a_credential_template_carries_no_sign_in_identifier_placeholder():
    """ET-7 (d). Mutation caught: a code or link template gaining an email, SAP ID or Unique User ID value."""
    identifiers = {"email", "sap", "sap_id", "unique_user_id", "recipient", "username", "login"}
    for spec in REGISTRY.values():
        if spec.kind == Kind.CREDENTIAL:
            assert not identifiers & set(spec.names), spec.key


def test_only_name_may_appear_in_a_subject_and_a_credential_is_never_allowed_there():
    for spec in REGISTRY.values():
        # OD-42 (ED-02) deliberate change: `email_changed` has no `name` placeholder at all (an attacker who
        # holds the account can set the name), so its subject takes no placeholder.
        # 4.7b1 AN-11 (ET-8 amended for ONE template): the announcement subject has the severity and title.
        expected = {"email_changed": (), "announcement": ("name", "title", "severity_label")}.get(
            spec.key, ("name",)
        )
        assert spec.subject_names == expected, spec.key
        assert not set(spec.credential_names) & set(spec.subject_names)


@pytest.mark.parametrize(
    ("body_edit", "message"),
    [
        (lambda b: b + "{{ nope }}", "Unknown placeholder: nope. Allowed:"),
        (lambda b: b + "{{ name }", "malformed placeholder"),
        (lambda b: b + "{{}}", "malformed placeholder"),
        (lambda b: b + "{{ }}", "malformed placeholder"),
        (lambda b: b.replace("{{ code }}", "{{{ code }}}"), "malformed placeholder"),
        (lambda b: b + "}} stray", "malformed placeholder"),
        (lambda b: b + "{{ Name }}", "malformed placeholder"),  # names are lower case
        (lambda b: b + "{{\nname }}", "malformed placeholder"),  # L-3: a newline inside the braces
        (lambda b: b + "{{ na me }}", "malformed placeholder"),
        (lambda b: b + "{{ name.upper }}", "malformed placeholder"),  # no attribute access
        (lambda b: b + "{{ name|upper }}", "malformed placeholder"),  # no filters
        (lambda b: b + "{{ 1 }}", "malformed placeholder"),
    ],
)
def test_placeholder_syntax_is_exact(body_edit, message):
    """ET-3, L-3. Mutation caught: a looser token pattern, or a missing leftover-brace check."""
    refused(OTP, "body", message, body=body_edit(OTP.body))


@pytest.mark.parametrize("spacing", ["{{code}}", "{{ code }}", "{{\tcode\t}}", "{{   code   }}"])
def test_spaces_and_tabs_inside_the_braces_are_allowed(spacing):
    assert check(OTP, body=OTP.body.replace("{{ code }}", spacing)) == {}


def test_a_placeholder_not_allowed_in_the_subject_is_refused():
    refused(OTP, "subject", "Not allowed in the subject: greeting", subject="Hi {{ greeting }}")
    refused(OTP, "subject", "Not allowed in the subject: validity_minutes", subject="{{ validity_minutes }}")
    assert check(OTP, subject="Hello {{ name }}") == {}


@pytest.mark.parametrize(
    ("spec", "token"),
    [
        (OTP, "code"),
        (REGISTRY["reset_otp"], "code"),
        (REGISTRY["profile_otp"], "code"),
        (LINK, "setup_link"),
        (REJECT, "reason"),
        (ALARM, "changed_at"),
    ],
)
def test_each_required_placeholder_must_be_in_the_body(spec, token):
    """ET-6. Mutation caught: dropping a required flag."""
    body = spec.body.replace("{{ " + token + " }}", "(removed)")
    refused(spec, "body", f"Must contain {{{{ {token} }}}}", body=body)


def test_a_credential_appears_exactly_once_and_never_in_the_subject():
    """ET-7 (a). Mutation caught: allowing a repeat (a second, decoy position) or a subject use."""
    refused(OTP, "body", "{{ code }} must appear exactly once", body=OTP.body + "\nAgain: {{ code }}\n")
    refused(OTP, "subject", "Not allowed in the subject: code", subject="Your code {{ code }}")
    refused(
        LINK,
        "body",
        "{{ setup_link }} must appear exactly once",
        body=LINK.body + "\n{{ setup_link }}\n",
    )


@pytest.mark.parametrize(
    "variant",
    ["x{{ code }}", "{{ code }}x", "({{ code }})", "is:{{ code }}", "{{ code }}."],
)
def test_a_code_must_have_a_space_or_a_line_break_on_both_sides(variant):
    """ET-7 (b). Mutation caught: dropping the boundary check."""
    refused(
        OTP,
        "body",
        "{{ code }} must have a space or a line break on both sides",
        body=OTP.body.replace("{{ code }}", variant),
    )


def test_a_code_inside_a_url_is_refused():
    errors = check(OTP, body=OTP.body.replace("{{ code }}", "https://e.test/?c={{ code }}"))
    assert "body" in errors


def test_a_code_at_the_start_or_end_of_the_text_or_a_line_is_allowed():
    assert check(OTP, body="{{ code }}\nthen {{ greeting }}") == {}
    assert check(OTP, body="Use\n{{ code }}") == {}
    assert check(OTP, body="Use {{ code }}\tnow") == {}


@pytest.mark.parametrize("line", ["Go to {{ setup_link }}", "{{ setup_link }} now", "> {{ setup_link }}"])
def test_a_setup_link_must_be_alone_on_its_line(line):
    """ET-7 (b). Mutation caught: treating the link like a code."""
    body = LINK.body.replace("{{ setup_link }}", line)
    refused(LINK, "body", "{{ setup_link }} must be alone on its line", body=body)
    assert check(LINK, body=LINK.body.replace("{{ setup_link }}", "  {{ setup_link }}\t")) == {}


@pytest.mark.parametrize(
    ("addition", "message"),
    [
        ("see https://evil.example/login", "Must not contain a link (://)"),
        ("HTTP://EVIL.EXAMPLE", "Must not contain a link (://)"),
        ("see www.evil", "Must not contain a web address (www.)"),
        ("WWW.EVIL", "Must not contain a web address (www.)"),
        ("write to help@evil", "Must not contain an @ sign"),
        ("ask @someone", "Must not contain an @ sign"),
        ("visit techfiesta-verify.in", "Must not contain a domain name (techfiesta-verify.in)"),
        ("visit Evil.Example", "Must not contain a domain name (evil.example)"),
        ("visit a.b.c.org", "Must not contain a domain name"),
        ("host 10.0.0.1 now", "Must not contain an IP address (10.0.0.1)"),
        ("host 192.168.1.20", "Must not contain an IP address (192.168.1.20)"),
        (chr(0xFF57) * 3 + chr(0xFF0E) + "evil", "Must not contain a web address (www.)"),  # NFKC
        ("evil" + chr(0x3002) + "com", "Must not contain a domain name (evil.com)"),  # ideographic full stop
        ("evil" + chr(0xFF0E) + "com", "Must not contain a domain name (evil.com)"),
    ],
)
@pytest.mark.parametrize("spec", [OTP, LINK, ALARM], ids=["otp", "setup-link", "security"])
def test_the_link_rule_covers_credential_and_security_templates(spec, addition, message):
    """M-1 (a), (c). Mutation caught: any one of the five refusals missing, a rule skipped for the SECURITY
    kind, or no NFKC and case folding."""
    refused(spec, "body", message, body=spec.body + "\n" + addition + "\n")
    refused(spec, "subject", message, subject=addition)


@pytest.mark.parametrize("addition", ["Mr. Smith", "e.g. this", "Version 2.0", "Hello there.Thanks", "a.b"])
def test_ordinary_punctuation_is_not_mistaken_for_a_domain_or_a_host(addition):
    """Mutation caught: a link rule so broad that normal sentences are refused."""
    if "there.Thanks" in addition:  # no space after the full stop: a domain-like token, refused
        assert "body" in check(OTP, body=OTP.body + addition)
    else:
        assert check(OTP, body=OTP.body + "\n" + addition + "\n") == {}


def test_a_placeholder_cannot_complete_a_domain():
    """The literal text is checked with placeholders removed and with a letter in their place."""
    for body in ("{{ name }}.in", "see{{ name }}.example", "x.{{ name }}"):
        errors = check(OTP, body=OTP.body + "\n" + body + "\n")
        assert "domain name" in errors.get("body", ""), body


def test_the_notice_kind_has_no_link_rule():
    """Only the CREDENTIAL and SECURITY kinds carry it (4.7a M-1; FR-TEAM-12, FR-TEAM-13 are notices)."""
    assert check(NOTICE, body=NOTICE.body + "\nSee https://www.example.org or mail help@example.org\n") == {}
    assert check(REJECT, body=REJECT.body + "\nCall 10.0.0.1\n") == {}


@pytest.mark.parametrize("run", ["0000", "12 34", "1-2-3-4", "1.2.3.4.5", "123456", "1 2 3 4 5 6"])
def test_a_credential_template_refuses_a_run_of_four_digits(run):
    """M-1 (d): a literal decoy code could drive users into the SD-98 lockout. Mutation caught: a threshold
    of five, or separators not counting, in the body or in the subject."""
    for field, errors in (
        ("body", check(OTP, body=OTP.body + "\nCode " + run + "\n")),
        ("subject", check(OTP, subject="Code " + run + " now")),
    ):
        message = errors.get(field, "")
        assert "four or more digits" in message or "IP address" in message, (field, errors)


@pytest.mark.parametrize(
    "separator",
    ["  ", "\t", "/", ",", ", ", "_", " - ", chr(0x2010), chr(0x2013), chr(0x2212), chr(0x2009)],
    ids=["two-spaces", "tab", "slash", "comma", "comma-space", "underscore", "spaced-hyphen", "hyphen",
         "en-dash", "minus", "thin-space"],
)  # fmt: skip
def test_up_to_three_separator_characters_still_join_digits(separator):
    """Implementation review H M-1. Mutation caught: only a single space, hyphen or dot joining digits."""
    digits = "48" + separator + "29" + separator + "13"
    refused(OTP, "body", "four or more digits", body=OTP.body + "\n" + digits + "\n")


def test_the_digit_rule_reads_normalised_text_and_an_empty_name():
    """Full-width digits are digits, and a name can render empty, so `12{{ name }}34` can show 1234."""
    full_width = "".join(chr(0xFF10 + int(d)) for d in "1234")
    refused(OTP, "body", "four or more digits", body=OTP.body + "\n" + full_width + "\n")
    refused(OTP, "body", "four or more digits", body=OTP.body + "\n12{{ name }}34\n")


def _one_code(line: str) -> str:
    """A body that holds `line` and exactly one `{{ code }}`, so only the digit rule can refuse it."""
    return "Hello.\n\n" + line + "\n" + ("" if "{{ code }}" in line else "Your code is: {{ code }}\n")


@pytest.mark.parametrize(
    "line",
    [
        "12 {{ validity_minutes }} 34",
        "9 {{ code }}",
        "{{ code }} 7",
        "{{ code }} 123",
        "9-{{ validity_minutes }}-99",
        "{{ validity_minutes }}{{ validity_minutes }}",
        "{{ code }} - {{ validity_minutes }}",
    ],
)
def test_a_digit_or_number_right_next_to_a_number_placeholder_is_refused(line):
    """Implementation review H M-1, B L-1: the code and the validity show digits, so `9 {{ code }}` would show
    "9 482913" and `{{ validity_minutes }}{{ validity_minutes }}` "1010". Mutation caught: a number
    placeholder read as one digit, or as nothing."""
    refused(OTP, "body", "digits right next to a placeholder", body=_one_code(line))


@pytest.mark.parametrize(
    "line",
    ["Batch 123 {{ greeting }}", "{{ greeting }} 123", "Valid for {{ validity_minutes }} minutes, 3 tries"],
)
def test_text_beside_a_name_or_greeting_is_not_read_as_a_number(line):
    """A name never shows a digit (`safe_name`), so digits beside it are not refused (review H L-9). Mutation
    caught: every placeholder read as a number."""
    assert check(OTP, body=_one_code(line)) == {}


@pytest.mark.parametrize("text", ["Techfiesta '26", "valid for 10 minutes", "room 101", "12 and 34 then 5"])
def test_short_digit_runs_are_allowed(text):
    """Mutation caught: refusing every digit."""
    assert check(OTP, body=OTP.body + "\n" + text + "\n") == {}


def test_the_digit_rule_is_for_credential_and_security_templates():
    """Implementation review H L-1: the takeover alarm must not carry a phone-scam number. Notices may hold
    numbers. Mutation caught: the digit rule for CREDENTIAL only, or for every kind."""
    refused(ALARM, "body", "four or more digits", body=ALARM.body + "\nCall 98765 43210\n")
    refused(ALARM, "body", "digits right next to", body=ALARM.body + "\nAt {{ changed_at }} 5\n")
    assert check(NOTICE, body=NOTICE.body + "\nReference 123456\n") == {}
    assert check(REJECT, body=REJECT.body + "\nCall 98765 43210\n") == {}


INVISIBLES = (0x200D, 0x200C, 0x034F, 0xFE0F, 0x3164, 0x115F, 0xFFA0, 0x180B, 0x17B4, 0xE0100)


@pytest.mark.parametrize("code_point", INVISIBLES, ids=[f"U+{c:04X}" for c in INVISIBLES])
def test_an_invisible_character_cannot_split_a_domain_or_a_digit_run(code_point):
    """Implementation review H H-1, B M-1: each character is accepted in text, but the rules read past it.
    Mutation caught: `fold` keeping invisible characters (the domain and the decoy code would pass)."""
    char = chr(code_point)
    assert check(OTP, body=OTP.body + "\nplain" + char + "text\n") == {}  # the character itself is allowed
    refused(OTP, "body", "a domain name", body=OTP.body + "\nVisit techfiesta-verify" + char + ".in\n")
    refused(ALARM, "body", "Must not contain", body=ALARM.body + "\nSee www" + char + ".example.in\n")
    refused(OTP, "body", "four or more digits", body=OTP.body + "\n" + char.join("481927") + "\n")


def test_a_hex_or_short_form_ip_host_is_refused():
    """Implementation review H L-2: browsers resolve these forms too."""
    refused(OTP, "body", "an IP address", body=OTP.body + "\nGo to 0x5d.0xb8.0xd8.0x22\n")
    for host in ("0135.0270.0330.042", "93.184.55330"):  # octal and short forms: the digit rule refuses them
        refused(OTP, "body", "four or more digits", body=OTP.body + "\nGo to " + host + "\n")


@pytest.mark.parametrize("spec", [OTP, ALARM, NOTICE], ids=["credential", "security", "notice"])
def test_a_subject_cannot_carry_an_encoded_word(spec):
    """Implementation review B M-2: an ASCII subject is sent as typed, and mail programs decode
    `=?utf-8?q?...?=` into other text. Mutation caught: no `=?` rule, or one for some kinds only."""
    refused(spec, "subject", "=?", subject="=?utf-8?q?techfiesta-verify=2Ein?=")
    refused(spec, "subject", "=?", subject="Hi =?{{ name }}")


def test_the_subject_is_one_line_within_its_cap_and_not_blank():
    """ET-8. Mutation caught: a newline in a subject (header injection), no cap, a blank subject."""
    refused(OTP, "subject", "Must be a single line", subject="Hello\nBcc: x@evil.example")
    refused(OTP, "subject", "Must be a single line", subject="Hello\rthere")
    refused(OTP, "subject", "at most 200 characters", subject="a" * 201)
    assert check(OTP, subject="a" * 200) == {}
    refused(OTP, "subject", "Must not be blank", subject="   ")
    refused(OTP, "subject", "Must be text", subject=7)


def test_the_body_has_a_cap_and_must_not_be_blank():
    refused(OTP, "body", "at most 10000 characters", body="{{ code }} " + "a" * 10_000)
    refused(OTP, "body", "Must not be blank", body="  \n ")
    refused(OTP, "body", "Must be text", body=["x"])
    assert check(NOTICE, body="a" * 10_000) == {}


@pytest.mark.parametrize("bad", [chr(0), chr(0x2028), chr(0x2029), chr(0x202E), chr(0x200B), chr(7), chr(13)])
def test_control_format_and_separator_characters_are_refused_in_the_text(bad):
    """TD-35. Mutation caught: allowing NUL (a 500 at PostgreSQL), bidi overrides or line separators."""
    errors = check(
        OTP, subject="Hello " + bad + " there", body=OTP.body.replace("ignore", "ig" + bad + "nore")
    )
    wanted = "single line" if bad == chr(13) else "control characters"  # a lone CR is a line break first
    assert wanted in errors["subject"], errors
    assert "control characters" in errors["body"], errors


def test_newlines_and_tabs_are_allowed_in_the_body_and_a_zero_width_joiner_is_kept():
    assert check(OTP, body=OTP.body + "\n\tnote" + chr(0x200D) + "x\n") == {}


@pytest.mark.parametrize(
    "literal", ["{0.__class__}", "%(x)s", "<script>alert(1)</script>", "${name}", "{% if x %}"]
)
def test_literal_syntax_of_other_languages_is_accepted_and_sent_as_typed(literal):
    """ET-3: no evaluator reads the text. Mutation caught: treating a single brace or a percent as syntax."""
    assert check(NOTICE, body=NOTICE.body + literal) == {}


def test_a_tone_change_to_a_credential_text_is_allowed():
    """The guards stop the dangerous edits, not rewording (K-2: the residual risk is accepted, SD-111)."""
    body = "{{ greeting }}\n\nYour sign-in code:\n{{ code }}\n\nIt lasts {{ validity_minutes }} minutes.\n"
    assert check(OTP, subject="Your code, {{ name }}", body=body) == {}


def test_a_later_slice_check_runs_and_cannot_be_skipped_by_a_valid_text():
    """ET-17: `TemplateSpec.extra_checks`. Mutation caught: ignoring the hook."""

    def forbid_refund(spec, subject, body):
        return {"body": "Refund wording is not allowed."} if "refund" in body.lower() else {}

    spec = dataclasses.replace(NOTICE, extra_checks=(forbid_refund,))
    assert check(spec, body=NOTICE.body + " a Refund") == {"body": "Refund wording is not allowed."}
    assert check(spec) == {}
