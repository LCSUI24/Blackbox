import json
import logging
from collections.abc import Callable, Iterator

import httpx
import pytest
from blackbox.queue import EventQueue
from blackbox.sender import BatchSender

KEY = "bbk_test_0000000000000000000000000000000000000000000"
URL = "http://localhost:8000"
SECRET = "SEEDED-SECRET-1"  # noqa: S105 - planted fake secret

Handler = Callable[[httpx.Request], httpx.Response]


def _event(i: int) -> dict[str, object]:
    return {"operation": "checkout", "safe_payload": {"note": f"{SECRET}-{i}"}}


@pytest.fixture
def make_sender() -> Iterator[Callable[[Handler, int], tuple[BatchSender, list]]]:
    senders: list[BatchSender] = []

    def make(handler: Handler, n_events: int) -> tuple[BatchSender, list]:
        calls: list[httpx.Request] = []

        def record(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return handler(request)

        q = EventQueue()
        for i in range(n_events):
            q.enqueue(_event(i))
        s = BatchSender(q, URL, KEY, transport=httpx.MockTransport(record))
        senders.append(s)
        return s, calls

    yield make
    for s in senders:
        s.stop()  # never started; unregisters atexit and closes the client


def _assert_clean_logs(caplog: pytest.LogCaptureFixture) -> None:
    assert caplog.records, "expected a drop to be logged"
    assert KEY not in caplog.text
    assert SECRET not in caplog.text


def test_body_shape_and_auth_header(make_sender) -> None:
    s, calls = make_sender(lambda r: httpx.Response(202), 3)
    assert s._flush() == 3
    assert len(calls) == 1
    req = calls[0]
    assert req.method == "POST"
    assert str(req.url) == URL + "/api/v1/events/batch"
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content) == {"events": [_event(i) for i in range(3)]}
    assert s.queue.get_drop_count() == 0


def test_empty_queue_sends_nothing(make_sender) -> None:
    s, calls = make_sender(lambda r: httpx.Response(202), 0)
    assert s._flush() == 0
    assert calls == []


def test_250_events_become_three_posts_of_at_most_100(make_sender) -> None:
    s, calls = make_sender(lambda r: httpx.Response(202), 250)
    s.flush()
    sizes = [len(json.loads(r.content)["events"]) for r in calls]
    assert sizes == [100, 100, 50]
    assert s.queue.get_drop_count() == 0


def test_5xx_retried_once_then_dropped(make_sender, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="blackbox.sender")
    s, calls = make_sender(lambda r: httpx.Response(503), 4)
    s._flush()
    assert len(calls) == 2
    assert s.queue.get_drop_count() == 4
    assert "503" in caplog.text and "4 events" in caplog.text
    _assert_clean_logs(caplog)


def test_5xx_then_success_is_not_dropped(make_sender) -> None:
    statuses = iter([500, 202])
    s, calls = make_sender(lambda r: httpx.Response(next(statuses)), 2)
    s._flush()
    assert len(calls) == 2
    assert s.queue.get_drop_count() == 0


def test_4xx_not_retried_and_dropped(make_sender, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="blackbox.sender")
    s, calls = make_sender(lambda r: httpx.Response(422), 5)
    s._flush()
    assert len(calls) == 1
    assert s.queue.get_drop_count() == 5
    assert "422" in caplog.text
    _assert_clean_logs(caplog)


@pytest.mark.parametrize(
    "exc", [httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout]
)
def test_connect_error_and_timeout_retried_once(make_sender, caplog, exc) -> None:
    caplog.set_level(logging.DEBUG, logger="blackbox.sender")

    def fail(request: httpx.Request) -> httpx.Response:
        raise exc(f"boom {KEY} {SECRET}", request=request)

    s, calls = make_sender(fail, 3)
    s._flush()  # must not raise
    assert len(calls) == 2
    assert s.queue.get_drop_count() == 3
    assert exc.__name__ in caplog.text
    _assert_clean_logs(caplog)


def test_connect_error_then_success_is_not_dropped(make_sender) -> None:
    attempts = iter([True, False])

    def flaky(request: httpx.Request) -> httpx.Response:
        if next(attempts):
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(202)

    s, calls = make_sender(flaky, 2)
    s._flush()
    assert len(calls) == 2
    assert s.queue.get_drop_count() == 0


def test_drop_counter_equals_events_lost_across_batches(make_sender) -> None:
    statuses = iter([202, 400, 503, 503])  # batch1 ok, batch2 4xx, batch3 5xx twice
    s, calls = make_sender(lambda r: httpx.Response(next(statuses)), 230)
    s.flush()
    assert len(calls) == 4
    assert s.queue.get_drop_count() == 100 + 30
