# ruff: noqa: S101, S603  (test assertions; subprocess runs of this interpreter with fixed arguments)
"""Isolation guards of the committed-row suite (Milestone A; owner-approved deviation from Task 10 plan §9.4).

`tests_committed/` commits real rows, including append-only audit rows, so it must only ever run as its own
session, never with `--reuse-db`, and only against a throwaway `test_*` database that is not the development
one. The guards live in `tests_committed/conftest.py` and, mirrored, in `tests/conftest.py`.

The session rules are proven by real `pytest --collect-only` subprocesses. Each one runs with the database
port pointed at a closed port, so a run that succeeds also proves that collecting touched no database.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import tests.conftest as main_conftest
import tests_committed.conftest as committed_conftest
from tests_committed.conftest import assert_throwaway_database

BACKEND = Path(__file__).resolve().parents[2]
THIS_FILE = "tests/core/test_committed_suite_isolation.py"  # a small `tests/` file keeps these runs fast


def _collect(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "TF_DB_PORT": "1"}  # no database is reachable: collecting must not need one
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _output(run: subprocess.CompletedProcess) -> str:
    return run.stdout + run.stderr


def _committed_lines(run: subprocess.CompletedProcess) -> list[str]:
    """Collected node ids that live in `tests_committed/`."""
    return [
        line for line in run.stdout.replace("\\", "/").splitlines() if line.startswith("tests_committed/")
    ]


def test_the_committed_suite_collects_on_its_own():
    run = _collect("tests_committed")
    assert run.returncode == 0, _output(run)
    assert any("test_admin_set_concurrency.py" in line for line in _committed_lines(run))


def test_the_main_suite_collects_without_the_committed_suite():
    run = _collect(THIS_FILE)
    assert run.returncode == 0, _output(run)
    assert not _committed_lines(run)


def test_the_default_run_collects_the_main_suite_and_never_the_committed_one():
    run = _collect()  # testpaths = ["tests"]
    assert run.returncode == 0, _output(run)
    assert "tests/core/test_committed_suite_isolation.py" in run.stdout.replace("\\", "/")
    assert not _committed_lines(run)


@pytest.mark.parametrize("first", ["tests_committed", THIS_FILE])
def test_a_session_mixing_both_suites_is_refused_whichever_comes_first(first):
    second = THIS_FILE if first == "tests_committed" else "tests_committed"
    run = _collect(first, second)
    assert run.returncode != 0, _output(run)
    assert "must run as its own session" in _output(run)


def test_the_committed_suite_refuses_reuse_db():
    run = _collect("tests_committed", "--reuse-db")
    assert run.returncode != 0, _output(run)
    assert "--reuse-db" in _output(run)


def test_the_throwaway_database_guard_accepts_only_a_test_database_other_than_development(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "techfiesta_dev")

    def connection_to(name: str):
        return SimpleNamespace(execute=lambda sql: SimpleNamespace(fetchone=lambda: (name,)))

    assert assert_throwaway_database(connection_to("test_techfiesta_dev")) == "test_techfiesta_dev"
    for refused in ("techfiesta_dev", "postgres", "production"):
        with pytest.raises(pytest.exit.Exception):  # the whole session stops: nothing is written
            assert_throwaway_database(connection_to(refused))
    monkeypatch.setenv("TF_DB_NAME", "test_shared")  # a development database that itself starts with test_
    with pytest.raises(pytest.exit.Exception):
        assert_throwaway_database(connection_to("test_shared"))


@pytest.mark.django_db
def test_this_session_runs_on_pytest_djangos_throwaway_database():
    from django.db import connection

    assert connection.settings_dict["NAME"].startswith("test_")
    assert connection.settings_dict["NAME"] != os.environ.get("TF_DB_NAME")


def _item(path: Path):
    return SimpleNamespace(nodeid=path.name, path=path)


def test_each_conftest_refuses_the_other_suites_items_on_its_own():
    """The two guards are separate hooks (the subprocess runs above load both); each one refuses alone."""
    config = SimpleNamespace(getoption=lambda name, default=None: False)
    main_item = _item(BACKEND / "tests" / "core" / "test_health.py")
    committed_item = _item(BACKEND / "tests_committed" / "test_admin_set_concurrency.py")

    main_conftest.pytest_collection_modifyitems(config, [main_item])  # its own suite: fine
    committed_conftest.pytest_collection_modifyitems(config, [committed_item])
    with pytest.raises(pytest.UsageError, match="never together with"):
        main_conftest.pytest_collection_modifyitems(config, [main_item, committed_item])
    with pytest.raises(pytest.UsageError, match="its own session"):
        committed_conftest.pytest_collection_modifyitems(config, [committed_item, main_item])
    reuse = SimpleNamespace(getoption=lambda name, default=None: name == "reuse_db")
    with pytest.raises(pytest.UsageError, match="--reuse-db"):
        committed_conftest.pytest_collection_modifyitems(reuse, [committed_item])
