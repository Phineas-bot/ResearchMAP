import json
import logging
import sys

from app.system.observability import CorrelationIdFilter, JsonLogFormatter, correlation_scope


def format_record(record: logging.LogRecord) -> dict[str, object]:
    return json.loads(JsonLogFormatter().format(record))


def make_record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("researchmap.test", logging.INFO, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_log_records_carry_the_active_correlation_id_and_fields() -> None:
    with correlation_scope("82a66293-6d12-491f-a461-70e7392b1277"):
        payload = format_record(make_record("job succeeded", job_id="job-1"))

    assert payload["message"] == "job succeeded"
    assert payload["correlation_id"] == "82a66293-6d12-491f-a461-70e7392b1277"
    assert payload["job_id"] == "job-1"
    assert payload["level"] == "INFO"


def test_correlation_scope_is_restored_after_exit() -> None:
    with correlation_scope("outer"):
        with correlation_scope("inner"):
            pass
        payload = format_record(make_record("after"))

    assert payload["correlation_id"] == "outer"
    assert "correlation_id" not in format_record(make_record("outside"))


def test_exceptions_are_reduced_to_their_type() -> None:
    try:
        raise RuntimeError("password=secret")
    except RuntimeError:
        record = logging.LogRecord(
            "researchmap.test",
            logging.ERROR,
            __file__,
            1,
            "failed",
            None,
            exc_info=sys.exc_info(),
        )

    rendered = JsonLogFormatter().format(record)

    assert json.loads(rendered)["exception_type"] == "RuntimeError"
    assert "password=secret" not in rendered


def test_filter_stamps_correlation_when_the_record_is_emitted() -> None:
    record = make_record("stored")
    with correlation_scope("request-1"):
        CorrelationIdFilter().filter(record)

    assert format_record(record)["correlation_id"] == "request-1"
