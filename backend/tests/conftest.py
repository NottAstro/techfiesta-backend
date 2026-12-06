"""Shared pytest fixtures.

Requirement traceability: tests that prove an SRS requirement carry an `srs` marker citing requirement and
AT IDs, or are named `test_AT_<AREA>_<NN>_...`; scripts/srs_trace.py reads both to set each requirement's
status in docs/REQUIREMENT_TRACEABILITY.md.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def srs_trace():
    """The documentation tool scripts/srs_trace.py, loaded as a module."""
    spec = importlib.util.spec_from_file_location("srs_trace", REPO_ROOT / "scripts" / "srs_trace.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["srs_trace"] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def srs_doc(srs_trace):
    """The parsed SRS (docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md)."""
    return srs_trace.load(srs_trace.DEFAULT_SRS)
