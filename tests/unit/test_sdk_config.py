from collections.abc import Iterator

import blackbox
import pytest
from blackbox import ConfigurationError, get_drop_count, init
from blackbox import config as sdk_config

KEY = "bbk_test_0000000000000000000000000000000000000000000"


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for var in ("SDK_COLLECTOR_URL", "SDK_PROJECT_KEY", "SDK_ALLOW_INSECURE_HTTP"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(sdk_config, "_sdk", None)
    yield


def test_insecure_remote_http_rejected_without_flag() -> None:
    with pytest.raises(ConfigurationError):
        init("http://api:8000", KEY, start_sender=False)
    assert sdk_config.get_sdk() is None


def test_insecure_remote_http_accepted_with_flag() -> None:
    sdk = init("http://api:8000", KEY, allow_insecure_http=True, start_sender=False)
    assert sdk.config.collector_url == "http://api:8000"


def test_insecure_remote_http_accepted_with_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SDK_ALLOW_INSECURE_HTTP", "true")
    assert (
        init("http://api:8000", KEY, start_sender=False).config.allow_insecure_http
        is True
    )


@pytest.mark.parametrize(
    "url", ["http://localhost:8000", "http://127.0.0.1", "https://api:8000"]
)
def test_local_http_and_https_accepted(url: str) -> None:
    init(url, KEY, start_sender=False)


@pytest.mark.parametrize("url", ["ftp://api", "api:8000", "https://"])
def test_malformed_url_rejected(url: str) -> None:
    with pytest.raises(ConfigurationError):
        init(url, KEY, allow_insecure_http=True, start_sender=False)


def test_env_fallback_for_url_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SDK_COLLECTOR_URL", "https://collector.example/")
    monkeypatch.setenv("SDK_PROJECT_KEY", KEY)
    cfg = init(start_sender=False).config
    assert cfg.collector_url == "https://collector.example"
    assert cfg.project_key == KEY


def test_missing_key_rejected() -> None:
    with pytest.raises(ConfigurationError):
        init("https://collector.example", start_sender=False)


def test_defaults() -> None:
    cfg = init("https://collector.example", KEY, start_sender=False).config
    assert cfg.safe_fields == {}
    assert cfg.queue_capacity == 1000
    assert cfg.allow_insecure_http is False


def test_unknown_schema_type_rejected() -> None:
    with pytest.raises(ConfigurationError):
        init(
            "https://c.example",
            KEY,
            safe_fields={"checkout": {"balance": "money"}},
            start_sender=False,
        )


def test_zero_capacity_rejected() -> None:
    with pytest.raises(ConfigurationError):
        init("https://c.example", KEY, queue_capacity=0, start_sender=False)


def test_project_key_not_in_repr() -> None:
    assert KEY not in repr(init("https://c.example", KEY, start_sender=False).config)


def test_get_drop_count() -> None:
    assert get_drop_count() == 0  # before init
    sdk = init("https://c.example", KEY, queue_capacity=1, start_sender=False)
    sdk.queue.enqueue({})
    sdk.queue.enqueue({})
    assert blackbox.get_drop_count() == 1


def test_init_starts_sender_and_reinit_stops_previous() -> None:
    first = init("https://c.example", KEY)
    assert first.sender is not None and first.sender.is_alive()
    assert first.sender.url == "https://c.example/api/v1/events/batch"
    second = init("https://c.example", KEY, start_sender=False)
    assert not first.sender.is_alive()
    assert second.sender is None


def test_zero_flush_interval_rejected() -> None:
    with pytest.raises(ConfigurationError):
        init("https://c.example", KEY, flush_interval_s=0, start_sender=False)
