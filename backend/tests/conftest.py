"""Shared pytest fixtures.

Requirement traceability: tests that prove an SRS requirement carry `@pytest.mark.srs("<ID>", ...)` or are
named `test_AT_<AREA>_<NN>_...`; scripts/srs_trace.py reads both to set each requirement's status in
docs/REQUIREMENT_TRACEABILITY.md.
"""
