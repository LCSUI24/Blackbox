"""SDK configuration, ``init(...)`` and the module-level SDK singleton.

Stdlib ``dataclass`` instead of pydantic-settings keeps ``httpx`` the only
runtime dependency. Env vars (``SDK_*``) are read in ``init`` only.
"""

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from blackbox.invariants import Rule, RuleError, validate_rules
from blackbox.queue import DEFAULT_CAPACITY, EventQueue
from blackbox.schema import _TYPES
from blackbox.sender import BatchSender

_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


class ConfigurationError(ValueError):
    """Raised by ``init`` for an invalid SDK configuration."""


@dataclass(frozen=True)
class Config:
    """Validated SDK settings. ``project_key`` is excluded from ``repr``."""

    collector_url: str  # base URL; the sender appends /api/v1/events/batch
    project_key: str = field(repr=False)
    safe_fields: dict[str, dict[str, str]] = field(default_factory=dict)
    queue_capacity: int = DEFAULT_CAPACITY
    allow_insecure_http: bool = False
    app_root: str = field(default_factory=os.getcwd)
    invariants: dict[str, tuple[Rule, ...]] = field(default_factory=dict)


@dataclass
class SDK:
    """Process-wide SDK state: config, event queue and batch sender."""

    config: Config
    queue: EventQueue
    sender: BatchSender | None = None


_sdk: SDK | None = None


def init(
    collector_url: str | None = None,
    project_key: str | None = None,
    *,
    safe_fields: Mapping[str, Mapping[str, str]] | None = None,
    queue_capacity: int = DEFAULT_CAPACITY,
    allow_insecure_http: bool = False,
    app_root: str | None = None,
    flush_interval_s: float = 1.0,
    start_sender: bool = True,
    invariants: Sequence[Mapping[str, Any]] | None = None,
) -> SDK:
    """Validate config and install the process-wide SDK.

    Args:
        collector_url: Collector base URL (e.g. ``https://collector.example``).
            Falls back to ``SDK_COLLECTOR_URL``.
        project_key: Project key (``bbk_...``). Falls back to
            ``SDK_PROJECT_KEY``. Never logged.
        safe_fields: ``{operation: {field: type_name}}`` with type names
            ``str``, ``int``, ``float``, ``bool``. Default: empty.
        queue_capacity: Event queue capacity (default 1,000; must be >= 1).
        allow_insecure_http: Permit plain ``http`` to a non-local host. Also
            enabled by ``SDK_ALLOW_INSECURE_HTTP=true``.
        app_root: Root for relative exception file paths. Default: cwd.
        flush_interval_s: Seconds between background batch flushes.
        start_sender: Start the background ``BatchSender`` (default True).
            Tests that read the queue directly pass False. A previous SDK's
            sender is stopped either way.
        invariants: Invariant_Rules as data (see ``blackbox.invariants``),
            validated against ``safe_fields`` and stored per operation.

    Returns:
        The installed ``SDK`` instance.

    Raises:
        ConfigurationError: Missing URL/key, bad URL, insecure non-local
            ``http`` without the flag, bad capacity, unknown schema type, or an
            invalid invariant rule (message names id and path, never values).
    """
    global _sdk
    url = collector_url or os.environ.get("SDK_COLLECTOR_URL", "")
    key = project_key or os.environ.get("SDK_PROJECT_KEY", "")
    insecure = (
        allow_insecure_http
        or os.environ.get("SDK_ALLOW_INSECURE_HTTP", "").lower() == "true"
    )
    if not url:
        raise ConfigurationError("collector_url is required")
    if not key:
        raise ConfigurationError("project_key is required")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigurationError("collector_url must be an http(s) URL with a host")
    if parts.scheme != "https" and parts.hostname not in _LOCAL_HOSTS and not insecure:
        raise ConfigurationError(
            "collector_url must use https unless the host is local or "
            "allow_insecure_http is set"
        )
    if queue_capacity < 1:  # maxsize 0 would make queue.Queue unbounded
        raise ConfigurationError("queue_capacity must be >= 1")
    if flush_interval_s <= 0:  # 0 would busy-loop the sender thread
        raise ConfigurationError("flush_interval_s must be > 0")
    schema = {op: dict(fields) for op, fields in (safe_fields or {}).items()}
    for op, fields in schema.items():
        for name, type_name in fields.items():
            if type_name not in _TYPES:
                raise ConfigurationError(
                    f"safe_fields[{op!r}][{name!r}]: unknown type {type_name!r}"
                )
    try:
        rules = validate_rules(invariants or [], schema)
    except RuleError as e:
        raise ConfigurationError(str(e)) from None
    config = Config(
        collector_url=url.rstrip("/"),
        project_key=key,
        safe_fields=schema,
        queue_capacity=queue_capacity,
        allow_insecure_http=insecure,
        app_root=app_root or os.getcwd(),
        invariants=rules,
    )
    if _sdk is not None and _sdk.sender is not None:
        _sdk.sender.stop()
    sdk = SDK(config=config, queue=EventQueue(queue_capacity))
    if start_sender:
        sdk.sender = BatchSender(
            sdk.queue, config.collector_url, key, flush_interval_s=flush_interval_s
        )
        sdk.sender.start()
    _sdk = sdk
    return _sdk


def flush(timeout: float = 5.0) -> None:
    """Best-effort synchronous send of everything queued (no-op without sender).

    Args:
        timeout: Seconds after which no new batch is started.
    """
    if _sdk is not None and _sdk.sender is not None:
        _sdk.sender.flush(timeout)


def get_sdk() -> SDK | None:
    """Return the installed SDK, or ``None`` before ``init``.

    Returns:
        The current ``SDK`` instance or ``None``.
    """
    return _sdk


def get_drop_count() -> int:
    """Return the Drop_Counter value (0 before ``init``).

    Returns:
        Number of events dropped so far.
    """
    return _sdk.queue.get_drop_count() if _sdk else 0
