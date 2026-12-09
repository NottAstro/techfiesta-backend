"""Exception and stack text is redacted too (B-02; NFR-SEC-4, FR-RBAC-14h).

No database. A real handler with the project filter and formatter captures the final output.
"""

import io
import logging
import sys

import pytest
from django.conf import settings

from apps.core.logging import REDACTED, RedactSecretsFilter

pytestmark = pytest.mark.srs("NFR-SEC-4", "FR-RBAC-14h", scope="infrastructure")


@pytest.fixture
def captured():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.addFilter(RedactSecretsFilter())
    logger = logging.getLogger("tests.exception_redaction")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    yield logger, stream
    logger.handlers = []


def test_secret_in_an_exception_message_is_masked(captured):
    logger, stream = captured
    try:
        raise ValueError("bad credentials password=hunter2 given")
    except ValueError:
        logger.exception("login failed")
    out = stream.getvalue()
    assert "hunter2" not in out
    assert "Traceback" in out
    assert "ValueError" in out
    assert REDACTED in out


def test_secret_in_a_chained_exception_is_masked(captured):
    logger, stream = captured
    try:
        try:
            raise KeyError("token=abc123def")
        except KeyError as inner:
            raise RuntimeError("wrapper") from inner
    except RuntimeError:
        logger.exception("failed")
    out = stream.getvalue()
    assert "abc123def" not in out
    assert "RuntimeError" in out
    assert "direct cause" in out


def test_psycopg_detail_values_are_masked(captured):
    logger, stream = captured
    try:
        raise RuntimeError(
            'duplicate key value violates unique constraint "x"\nDETAIL:  Key (email)=(a@b.example) exists.'
        )
    except RuntimeError:
        logger.exception("db")
    logger.error("DETAIL:  Key (token_hash)=(deadbeef) already exists.")
    out = stream.getvalue()
    assert "a@b.example" not in out
    assert "deadbeef" not in out
    assert "DETAIL: [REDACTED]" in out


@pytest.mark.parametrize(
    ("detail", "leaked"),
    [
        ("DETAIL:  Key (lower(email::text))=(a@b.test) already exists.", "a@b.test"),
        ("DETAIL:  Failing row contains (12, md5$abc$def, ...).", "md5$abc$def"),
    ],
)
def test_whole_detail_lines_are_masked_in_exc_text_and_msg(detail, leaked):
    try:
        raise RuntimeError(f"constraint violated\n{detail}")
    except RuntimeError:
        exc_info = sys.exc_info()
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, f"db error\n{detail}", (), exc_info)
    RedactSecretsFilter().filter(record)
    assert leaked not in record.exc_text and leaked not in record.msg
    assert "DETAIL: [REDACTED]" in record.exc_text and "DETAIL: [REDACTED]" in record.msg


def test_stack_info_is_masked(captured):
    logger, stream = captured
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", (), None)
    record.stack_info = 'File "x.py", line 1\n    call(password=hunter2)'
    RedactSecretsFilter().filter(record)
    assert "hunter2" not in record.stack_info
    assert REDACTED in record.stack_info


def test_a_real_stack_info_record_is_formatted_without_error(captured):
    logger, stream = captured
    logger.info("with stack", stack_info=True)
    assert "with stack" in stream.getvalue()
    assert "Stack (most recent call last)" in stream.getvalue()


def test_the_filter_clears_exc_info_and_is_idempotent():
    try:
        raise ValueError("password=hunter2")
    except ValueError:
        exc_info = sys.exc_info()
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", (), exc_info)
    flt = RedactSecretsFilter()
    flt.filter(record)
    first = (record.msg, record.exc_text, record.exc_info)
    assert record.exc_info is None
    assert "hunter2" not in record.exc_text
    flt.filter(record)
    assert (record.msg, record.exc_text, record.exc_info) == first


def test_the_django_logger_uses_only_the_filtered_handler():
    config = settings.LOGGING
    django_logger = config["loggers"]["django"]
    assert django_logger["handlers"] == ["console"]
    assert django_logger["propagate"] is False
    assert config["handlers"]["console"]["filters"] == ["redact_secrets"]
    assert config["filters"]["redact_secrets"]["()"] == "apps.core.logging.RedactSecretsFilter"


def test_celery_does_not_hijack_the_root_logger():
    assert settings.CELERY_WORKER_HIJACK_ROOT_LOGGER is False
