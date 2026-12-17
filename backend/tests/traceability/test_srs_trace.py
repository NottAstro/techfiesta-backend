"""The traceability tool reads test citations correctly, and the generated matrix is never stale."""

from __future__ import annotations

# Built from parts so this file does not itself contain marker calls or AT-named test definitions,
# which the real scan of backend/tests would otherwise count.
MARK = "pytest.mark." + "srs"
DEF = "def " + "test_"

SAMPLE = f"""
import pytest

pytestmark = {MARK}("FR-API-4")


@{MARK}("FR-DATA-6", "AT-RBAC-14", scope="infrastructure")
{DEF}x():
    pass


{DEF}AT_ACC_14_password_is_argon2():
    pass


@{MARK}("FR-NOPE-1")
{DEF}y():
    pass


@{MARK}("FR-API-5", scope="partial")
{DEF}z():
    pass
"""


def test_markers_and_at_named_tests_are_detected_with_their_scope(srs_trace, srs_doc, tmp_path):
    (tmp_path / "test_sample.py").write_text(SAMPLE, encoding="utf-8")
    cit = srs_trace.collect_test_citations(srs_doc, roots=[tmp_path])
    assert "FR-API-4" in cit.full  # module-level marker, default scope "full"
    assert "AT-ACC-14" in cit.full  # AT-named test
    assert "FR-DATA-6" in cit.infra
    assert "AT-RBAC-14" in cit.infra
    assert [cid for cid, _ in cit.unknown] == ["FR-NOPE-1"]
    assert [scope for scope, _ in cit.bad_scopes] == ["partial"]


def test_a_marker_with_unpacked_keywords_is_refused_not_read_as_full_scope(srs_trace, srs_doc, tmp_path):
    """Slice 4.15a: `**INFRA` hid the scope from the static reader, so infrastructure citations counted as
    full scope and FR-DATA-23 was wrongly rendered Tested. Mutation caught: drop the `**` refusal."""
    sample = f"""
import pytest

INFRA = {{"scope": "infrastructure"}}


@{MARK}("FR-DATA-23", **INFRA)
{DEF}y():
    pass
"""
    (tmp_path / "test_unpacked.py").write_text(sample, encoding="utf-8")
    cit = srs_trace.collect_test_citations(srs_doc, roots=[tmp_path])
    assert "FR-DATA-23" not in cit.full and "FR-DATA-23" not in cit.infra
    assert [scope for scope, _ in cit.bad_scopes] == ["**unpacked keywords"]


DUAL = f"""
import pytest

pytestmark = {MARK}("FR-API-4", scope="infrastructure")


@{MARK}("FR-API-4", "FR-DATA-6")
@{MARK}("FR-DATA-6", scope="infrastructure")
{DEF}both():
    pass


@{MARK}("AT-ACC-14", scope="infrastructure")
{DEF}AT_ACC_14_named():
    pass


@{MARK}("FR-API-5")
{DEF}one_scope_only():
    pass
"""


def test_one_test_citing_an_id_at_both_scopes_is_reported(srs_trace, srs_doc, tmp_path):
    """Module marks, decorators and the AT test name all count. Mutation caught: drop the `dual` scan."""
    (tmp_path / "test_dual.py").write_text(DUAL, encoding="utf-8")
    cit = srs_trace.collect_test_citations(srs_doc, roots=[tmp_path])
    assert sorted((cid, where.rsplit("::", 1)[1]) for cid, where in cit.dual) == [
        ("AT-ACC-14", "test_AT_ACC_14_named"),
        ("FR-API-4", "test_both"),
        ("FR-DATA-6", "test_both"),
    ]


def test_check_rejects_a_dual_scope_citation(srs_trace, srs_doc, tmp_path, monkeypatch):
    (tmp_path / "test_dual.py").write_text(DUAL, encoding="utf-8")
    monkeypatch.setattr(srs_trace, "TEST_ROOTS", [tmp_path])
    _, problems = srs_trace.render_matrix(srs_doc, srs_trace.Mapping(srs_trace.DEFAULT_MAP))
    assert any("FR-DATA-6 at both full and infrastructure scope" in p for p in problems)


def test_no_test_in_the_repository_cites_an_id_at_both_scopes(srs_trace, srs_doc):
    assert srs_trace.collect_test_citations(srs_doc).dual == []


def test_status_is_tested_only_when_evidence_is_complete(srs_trace):
    cit = srs_trace.Citations(
        full={"AT-1": ["f"], "R-direct": ["f"]},
        infra={"R-infra": ["f"], "AT-2": ["f"]},
        unknown=[],
        bad_scopes=[],
    )
    status = srs_trace.requirement_status
    assert status("R", ["AT-1"], cit) == "Tested"  # its only AT is fully tested
    assert status("R", ["AT-1", "AT-3"], cit) == "Partial"  # one AT still untested
    assert status("R-direct", [], cit) == "Tested"  # no SRS AT, cited directly in full
    assert status("R-direct", ["AT-3"], cit) == "Partial"  # direct citation cannot override an untested AT
    assert status("R-infra", [], cit) == "Partial"  # infrastructure-scope evidence only
    assert status("R", ["AT-2"], cit) == "Partial"
    assert status("R", [], cit) == "Pending"


def test_generated_traceability_documents_are_current(srs_trace):
    # Fails when docs/REQUIREMENT_TRACEABILITY.md or the SRS_ANALYSIS.md block is stale, a test cites an ID
    # the SRS does not define, or a requirement is unmapped. Fix with: py -3.12 -I scripts/srs_trace.py render
    assert srs_trace.main(["check"]) == 0
