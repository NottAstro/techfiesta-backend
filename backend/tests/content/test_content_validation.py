# ruff: noqa: S101  (test assertions)
"""Field and Markdown validation of the content API (plan §8; CS-13, CS-14, CS-15, OQ-1/SD-112, review M-5).

Pure: no database. The Markdown link scan normalises every destination (HTML entities decoded, backslash
escapes removed, whitespace and control characters stripped, case folded) before the allowlist, and covers
inline links, angle-bracket destinations, autolinks and reference definitions anywhere (block quotes and list
items included). Characters that cannot be typed into source are built with `chr()`."""

from __future__ import annotations

import pytest

from apps.content import validation as cv
from apps.events.validation import MAX_DESCRIPTION_LENGTH
from apps.festival.registry import ValueProblems

NUL, LS, PS, BIDI, TAB, NL = chr(0), chr(0x2028), chr(0x2029), chr(0x202E), chr(9), chr(10)
BAD_LINK = cv.LINK_MESSAGE

REFUSED_LINKS = [
    # scheme allowlist
    ("inline javascript", "[a](javascript:alert(1))"),
    ("inline data", "[a](data:text/html;base64,PHNjcmlwdD4=)"),
    ("inline http", "[a](http://example.org)"),
    ("inline vbscript", "[a](vbscript:x)"),
    ("inline file", "[a](file:///etc/passwd)"),
    ("inline relative", "[a](/admin)"),
    ("inline fragment", "[a](#top)"),
    ("inline empty", "[a]()"),
    ("inline protocol relative", "[a](//example.org)"),
    # the review M-5 cases
    ("entity-encoded scheme", "[a](&#x6A;avascript:alert(1))"),
    ("decimal entity", "[a](&#106;avascript:alert(1))"),
    ("named entity colon", "[a](javascript&colon;alert(1))"),
    ("tab inside the scheme", "[a](java&#9;script:alert(1))"),
    ("literal tab inside the scheme", f"[a](<java{TAB}script:alert(1)>)"),
    ("newline inside the scheme", "[a](java&#10;script:alert(1))"),
    ("backslash-escaped colon", "[a](javascript\\:alert(1))"),
    ("upper case", "[a](JAVASCRIPT:alert(1))"),
    ("mixed case", "[a](JaVaScRiPt:alert(1))"),
    ("angle bracket destination", "[a](<javascript:x>)"),
    ("autolink javascript", "<javascript:x>"),
    ("autolink data", "<data:text/html,x>"),
    ("autolink http", "<http://example.org>"),
    ("reference definition", "[a]: javascript:x"),
    ("reference definition angle", "[a]: <javascript:x>"),
    ("reference in a block quote", "> [a]: javascript:x"),
    ("reference in a nested quote", "> > [a]: javascript:x"),
    ("reference in a list item", "- [a]: data:x"),
    ("reference in a numbered item", "1. [a]: data:x"),
    ("reference in a quoted list", "> - [a]: data:x"),
    ("reference on the next line", "[a]:" + NL + "    javascript:x"),
    ("reference after text", "Some text." + NL + NL + "[a]: javascript:x"),
    ("later link in a long text", "fine [ok](https://example.org) and then [bad](javascript:x)"),
    ("image", "![x](https://example.org/a.png)"),
    ("image with a bad scheme", "![x](javascript:x)"),
    ("https with a space", "[a](<https://exa mple.org>)"),
    ("https with credentials", "[a](https://user:pw@example.org/)"),
    ("https with a control character", f"[a](<https://example.org/a{chr(1)}b>)"),
    ("mailto without an address", "[a](mailto:)"),
    ("mailto with a script", "[a](mailto:javascript:x)"),
    # review H M2 / B M-1: a candidate hidden inside another, or in a form the first scan skipped
    ("a destination nested in an unbalanced one", "[a](https://ok.org/([b](javascript:alert(1))"),
    ("a destination nested in an unterminated angle one", "[a](<https://ok.org/[b](javascript:alert(1))"),
    ("a reference with an escaped bracket label", "[x\\]]: javascript:alert(1)" + NL + NL + "[go][x\\]]"),
    ("a reference with a label across lines", "[a" + NL + "b]: javascript:x" + NL + NL + "[go][a b]"),
    ("a footnote-shaped reference", "[^x]: javascript:x" + NL + NL + "[go][^x]"),
    ("an autolink ended by a no-break space", "<javascript:alert(1)" + chr(0xA0) + ">"),
    ("an unclosed autolink", "<javascript:alert(1)"),
    ("a protocol-relative link", "[b](//evil.example)"),
    ("a bare http address", "see http://evil.example now"),
    ("a bare www address", "www.evil.example"),
    ("a bare www address in a sentence", "Visit WWW.evil.example today"),
]

ACCEPTED_LINKS = [
    "plain text with no link at all",
    "[a](https://example.org)",
    "[a](https://example.org/a?b=1&c=2#frag)",
    "[a](https://example.org/a_(b))",
    "[a](<https://example.org/a>)",
    "[a](HTTPS://EXAMPLE.ORG/x)",
    "[a](mailto:team@example.org)",
    "[a](mailto:team@example.org?subject=Hello)",
    "<https://example.org/x>",
    "<mailto:team@example.org>",
    "<team@example.org>",
    '[a]: https://example.org/x "A title"',
    "> [a]: https://example.org/x",
    "- [a]: https://example.org/x",
    "Prose with (parentheses), [brackets] and a [link](https://example.org/a_(b)) in it.",
    "A bare https address https://www.example.org/page is fine, and so is team@www.example.org.",
    "Mail [us](mailto:team@example.org) or see <https://example.org>.",
    "**bold** and _italic_ with `code` and a list:" + NL + "- one" + NL + "- two",
]


@pytest.mark.srs("FR-CNT-25", scope="infrastructure")
@pytest.mark.parametrize(("label", "text"), REFUSED_LINKS, ids=[r[0] for r in REFUSED_LINKS])
def test_a_link_or_image_that_is_not_https_or_mailto_is_refused_in_every_form(label, text):
    """M-5 (CS-14). Mutation caught: any one form left out of the scan, or normalisation removed (an encoded
    or tab-split scheme would pass a literal check)."""
    assert cv.link_problem(text) is not None, label


@pytest.mark.srs("FR-CNT-25", scope="infrastructure")
@pytest.mark.parametrize("text", ACCEPTED_LINKS)
def test_https_mailto_and_plain_text_are_accepted(text):
    """Mutation caught: a scan so strict that ordinary answers are refused."""
    assert cv.link_problem(text) is None


def test_the_refusal_messages_are_the_specific_ones():
    assert cv.link_problem("[a](javascript:x)") == BAD_LINK
    assert cv.link_problem("![x](https://example.org/a.png)") == cv.IMAGE_MESSAGE
    assert cv.link_problem("[a](<https://exa mple.org>)") == cv.LINK_SPACE_MESSAGE
    assert (
        cv.link_problem("[a](https://user:pw@example.org/)")
        == "Must be an absolute https:// URL with no credentials."
    )
    # Prose shaped like a reference definition is refused with advice on how to write it (every `]:` is
    # scanned, review M2/M-1); a real definition to an https link is still accepted.
    assert cv.link_problem("[Note]: bring your ID") == cv.REFERENCE_MESSAGE
    assert cv.link_problem("[x]: javascript:alert(1)") == cv.REFERENCE_MESSAGE
    assert cv.link_problem("Note: bring your ID") is None
    assert cv.link_problem("[map]: https://example.org/map\n\nSee [the map][map].") is None


@pytest.mark.parametrize(
    ("field", "value", "key"),
    [
        ("answer", "see [x](javascript:alert(1))", "answer"),
        ("biography", "see [x](data:text/html,x)", "biography"),
        ("answer", "![pic](https://example.org/p.png)", "answer"),
        ("answer", "a" + NUL + "b", "answer"),
        ("answer", "line" + LS + "break", "answer"),
        ("answer", "para" + PS + "graph", "answer"),
        ("answer", "right" + BIDI + "to left", "answer"),
        ("answer", "a" * 5001, "answer"),
        ("answer", "   ", "answer"),
        ("biography", "b" * 5001, "biography"),
        ("biography", "b" + NUL, "biography"),
    ],
)
def test_markdown_fields_refuse_links_images_control_characters_and_excess_length(field, value, key):
    """CS-13/CS-14. Mutation caught: any one rule removed from the Markdown path."""
    parse = cv.parse_faq if field == "answer" else cv.parse_speaker
    base = {"question": "Q?"} if field == "answer" else {"kind": "SPEAKER", "name": "N"}
    with pytest.raises(Exception) as refused:  # noqa: PT011  (an ApiError carrying the per-field errors)
        parse({**base, **({"answer": "x"} if field == "answer" else {}), field: value}, creating=True)
    assert key in refused.value.errors


@pytest.mark.parametrize("field", ["answer", "biography"])
def test_a_faq_answer_or_biography_with_more_than_200_link_candidates_is_refused(field):
    """Deliberate change to 4.2a (4.2b L-6, EF-15): the scan is bounded, so the cap applies to the FAQ answer
    and the biography too. 200 candidates are accepted, 201 are refused with the cap message.

    Mutation caught: the cap removed from the shared scan, or an off-by-one at 200 or 201."""
    link = "[a](https://e.org) "  # short: 201 of them stay under the 5000-character field limit
    parse = cv.parse_faq if field == "answer" else cv.parse_speaker
    base = {"question": "Q?"} if field == "answer" else {"kind": "SPEAKER", "name": "N"}
    assert parse({**base, field: link * 200}, creating=True)[field] == (link * 200).strip()
    with pytest.raises(Exception) as refused:  # noqa: PT011  (an ApiError carrying the per-field errors)
        parse({**base, field: link * 201}, creating=True)
    assert refused.value.errors[field] == "Too many links to check; split the text."


def test_a_markdown_field_allows_line_breaks_and_tabs_and_keeps_the_source_as_typed():
    value = "Line one" + NL + NL + TAB + "indented"
    assert cv.parse_faq({"question": "Q?", "answer": value}, creating=True)["answer"] == value
    assert cv.parse_speaker({"kind": "JUDGE", "name": "N", "biography": ""}, creating=True)["biography"] == ""


@pytest.mark.parametrize(
    ("parse", "fields", "key"),
    [
        (cv.parse_tier, {"name": "x" * 101}, "name"),
        (cv.parse_tier, {"name": "N", "description": "d" * 1001}, "description"),
        (cv.parse_sponsor, {"name": "x" * 201, "tier_id": 1}, "name"),
        (
            cv.parse_sponsor,
            {"name": "N", "tier_id": 1, "website_url": "https://" + "a" * 500 + ".org"},
            "website_url",
        ),
        (cv.parse_speaker, {"kind": "SPEAKER", "name": "x" * 201}, "name"),
        (cv.parse_speaker, {"kind": "SPEAKER", "name": "N", "title": "t" * 201}, "title"),
        (cv.parse_faq, {"question": "q" * 301, "answer": "A"}, "question"),
        (cv.parse_faq, {"question": "Q", "answer": "A", "category": "c" * 61}, "category"),
        (cv.parse_faq, {"question": "Q", "answer": "A", "keywords": ["k" * 51]}, "keywords[0]"),
        (cv.parse_faq, {"question": "Q", "answer": "A", "keywords": ["k"] * 31}, "keywords"),
    ],
)
def test_each_length_cap_is_enforced_at_the_limit_plus_one(parse, fields, key):
    """§8. Mutation caught: any cap removed or off by one."""
    with pytest.raises(Exception) as refused:  # noqa: PT011
        parse(fields, creating=True)
    assert key in refused.value.errors


def test_each_length_cap_accepts_exactly_the_limit():
    assert cv.parse_tier({"name": "x" * 100, "description": "d" * 1000}, creating=True)
    assert cv.parse_sponsor({"name": "x" * 200, "tier_id": 1}, creating=True)
    assert cv.parse_speaker(
        {"kind": "SPEAKER", "name": "x" * 200, "title": "t" * 200, "biography": "b" * 5000}, creating=True
    )
    assert cv.parse_faq(
        {
            "question": "q" * 300,
            "answer": "a" * 5000,
            "category": "c" * 60,
            "keywords": [f"{i:02d}" + "k" * 48 for i in range(30)],
        },
        creating=True,
    )
    assert MAX_DESCRIPTION_LENGTH > 5000  # the content limits are tighter than the event description's


@pytest.mark.srs("FR-CNT-17", scope="infrastructure")
@pytest.mark.parametrize(
    "link",
    [
        "https://user:pw@example.org/",
        "http://example.org",
        "ftp://example.org",
        "https://example.org/a b",
        "https://example.org/<x>",
        "https://example.org/" + chr(0x00E9),
        "https://[::1]/",
        "https://example.org:99999/",
        "javascript:alert(1)",
    ],
)
def test_a_website_must_be_a_plain_https_address_without_credentials(link):
    with pytest.raises(ValueProblems):
        cv.website_url("website_url", link)


def test_a_website_is_stored_with_a_lower_case_scheme_and_host_and_keeps_its_path_case():
    """M-3. Mutation caught: return the URL as typed (a mixed-case scheme failed the database CHECK, a
    500)."""
    assert cv.website_url("website_url", "HTTPS://X.ORG/a") == "https://x.org/a"
    assert (
        cv.website_url("website_url", "HtTpS://Www.Example.ORG:8443/Path?Q=1#F")
        == "https://www.example.org:8443/Path?Q=1#F"
    )
    assert cv.website_url("website_url", None) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["  one  ", "two  words"], ["one", "two words"]),
        (["a   b"], ["a b"]),
        ([], []),
        (["Ünï", "ok"], ["Ünï", "ok"]),
    ],
)
def test_keywords_are_trimmed_and_their_inner_spaces_collapsed(raw, expected):
    assert cv.keywords("keywords", raw) == expected


def test_keywords_distinct_ignoring_case_and_spacing_and_each_error_names_its_index():
    with pytest.raises(ValueProblems) as refused:
        cv.keywords("keywords", ["A b", "ok", "a   B", "", 3])
    assert set(refused.value.errors) == {"keywords[2]", "keywords[3]", "keywords[4]"}


def test_the_category_collapses_inner_spaces_and_may_be_empty():
    assert cv.category("category", "  Venue    info ") == "Venue info" and cv.category("category", "") == ""
    assert cv.category("category", "   ") == ""
    with pytest.raises(ValueProblems):
        cv.category("category", "c" * 61)
