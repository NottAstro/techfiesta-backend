# ruff: noqa: S101  (test assertions)
"""The public-content circuit breaker, half-open state (4.2a review H L5; H-2). Pure: no database, a fake
clock."""

from __future__ import annotations

import logging

import pytest

from apps.core.public_content import CircuitBreaker

LOGGER = "apps.core.public_content"


def make(now: list[float]) -> CircuitBreaker:
    breaker = CircuitBreaker(30.0)
    breaker.clock = lambda: now[0]
    return breaker


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_after_the_open_period_exactly_one_request_probes_and_the_others_keep_skipping():
    """Mutation caught: a breaker that lets every request through once the period ends (a stalled store would
    be hit by the whole flood at once)."""
    now = [100.0]
    breaker = make(now)
    assert breaker.is_open() is False  # closed: everyone proceeds
    breaker.trip("TimeoutError")
    assert [breaker.is_open() for _ in range(3)] == [True, True, True]
    now[0] += 31
    assert breaker.is_open() is False  # the probe
    assert [breaker.is_open() for _ in range(5)] == [True] * 5  # the others skip while it is in flight


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_a_successful_probe_closes_the_breaker_for_everyone():
    now = [100.0]
    breaker = make(now)
    breaker.trip("TimeoutError")
    now[0] += 31
    assert breaker.is_open() is False
    breaker.success()
    assert [breaker.is_open() for _ in range(4)] == [False] * 4


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_a_failed_probe_reopens_it_with_one_more_warning_and_the_others_still_skip(caplog):
    """Mutation caught: no new warning per opening, or a re-opening that lets a second probe through."""
    now = [100.0]
    breaker = make(now)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        breaker.trip("TimeoutError")
        now[0] += 31
        assert breaker.is_open() is False
        breaker.trip("TimeoutError")  # the probe failed
        assert [breaker.is_open() for _ in range(3)] == [True] * 3
        now[0] += 5
        breaker.trip("TimeoutError")  # a straggler failing while open: no new warning
    assert len([r for r in caplog.records if r.name == LOGGER]) == 2


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_a_probe_that_never_reports_is_replaced_after_another_period():
    now = [100.0]
    breaker = make(now)
    breaker.trip("TimeoutError")
    now[0] += 31
    assert breaker.is_open() is False  # a probe that dies without reporting
    now[0] += 10
    assert breaker.is_open() is True
    now[0] += 25
    assert breaker.is_open() is False  # replaced
