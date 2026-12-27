"""Thread-safe EventBus for decoupled RYNIS modules."""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from rynis.core.models import Event

EventHandler = Callable[[Event], None]
_logger = logging.getLogger(__name__)


class EventBus:
    """Simple synchronous publish/subscribe bus with error isolation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers[topic]
            if handler not in handlers:
                handlers.append(handler)

    def unsubscribe(self, topic: str, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers.get(topic)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def publish(self, topic: str, payload: dict[str, Any] | None = None) -> Event:
        event = Event(topic=topic, payload=dict(payload or {}))
        with self._lock:
            handlers = list(self._subscribers.get(topic, ())) + list(
                self._subscribers.get("*", ())
            )
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                _logger.exception("Event handler failed for topic '%s'", topic)
        return event
