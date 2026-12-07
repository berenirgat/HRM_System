"""Publish-Subscribe Event Bus with retries, duplicate detection, and fault isolation (Section 4.2.4, REL-08, REL-09)."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from platform_shared.logging_utils import get_logger, log_event, mask_dict


logger = get_logger("event-bus")


@dataclass
class EventEnvelope:
    event_type: str
    producer: str
    payload: dict[str, Any]
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SubscriberFn = Callable[[EventEnvelope], None]


@dataclass
class DeadLetterRecord:
    event: EventEnvelope
    subscriber_name: str
    attempts: int
    error: str
    failed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EventBus:
    """In-process Event Bus supporting controlled retries, idempotency, and dead-letter tracking."""

    def __init__(self, max_retries: int = 3, retry_delay_seconds: float = 0.02) -> None:
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self._subscribers: dict[str, list[tuple[str, SubscriberFn]]] = {}
        self._processed_per_subscriber: dict[tuple[str, str], set[str]] = {}
        self._history: list[dict[str, Any]] = []
        self._dead_letters: list[DeadLetterRecord] = []
        self._lock = threading.Lock()

    def subscribe(self, event_type: str, subscriber_name: str, handler: SubscriberFn) -> None:
        with self._lock:
            subs = self._subscribers.setdefault(event_type, [])
            if not any(name == subscriber_name for name, _ in subs):
                subs.append((subscriber_name, handler))

    def publish(self, event: EventEnvelope) -> dict[str, Any]:
        """Publish an event to all matching subscribers with fault isolation and retries."""
        with self._lock:
            handlers = list(self._subscribers.get(event.event_type, []))
            self._history.append(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "producer": event.producer,
                    "occurred_at": event.occurred_at,
                    "payload": mask_dict(event.payload),
                }
            )
            if len(self._history) > 200:
                self._history = self._history[-200:]

        log_event(
            logger,
            logging.INFO,
            "Publishing domain event",
            event_id=event.event_id,
            event_type=event.event_type,
            producer=event.producer,
            subscriber_count=len(handlers),
        )

        delivery_results: dict[str, str] = {}
        for sub_name, handler in handlers:
            dedup_key = (event.event_type, sub_name)
            with self._lock:
                seen = self._processed_per_subscriber.setdefault(dedup_key, set())
                if event.event_id in seen:
                    delivery_results[sub_name] = "DUPLICATE_SKIPPED"
                    continue

            last_exc: Exception | None = None
            delivered = False
            for attempt in range(1, self.max_retries + 1):
                try:
                    handler(event)
                    with self._lock:
                        self._processed_per_subscriber.setdefault(dedup_key, set()).add(event.event_id)
                    delivery_results[sub_name] = f"DELIVERED_ATTEMPT_{attempt}"
                    delivered = True
                    break
                except Exception as exc:  # noqa: BLE001 - intentional fault isolation (REL-08)
                    last_exc = exc
                    log_event(
                        logger,
                        logging.WARNING,
                        "Subscriber delivery failed; retrying",
                        event_id=event.event_id,
                        event_type=event.event_type,
                        subscriber=sub_name,
                        attempt=attempt,
                        error=str(exc),
                    )
                    if attempt < self.max_retries and self.retry_delay_seconds > 0:
                        time.sleep(self.retry_delay_seconds * attempt)

            if not delivered:
                err_msg = str(last_exc) if last_exc else "Unknown subscriber error"
                with self._lock:
                    self._dead_letters.append(
                        DeadLetterRecord(
                            event=event,
                            subscriber_name=sub_name,
                            attempts=self.max_retries,
                            error=err_msg,
                        )
                    )
                delivery_results[sub_name] = f"DEAD_LETTERED: {err_msg}"
                log_event(
                    logger,
                    logging.ERROR,
                    "Event moved to dead-letter queue after retries exhausted",
                    event_id=event.event_id,
                    event_type=event.event_type,
                    subscriber=sub_name,
                    error=err_msg,
                )

        return {"event_id": event.event_id, "deliveries": delivery_results}

    def get_history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._history[-limit:]))

    def get_dead_letters(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "event_id": d.event.event_id,
                    "event_type": d.event.event_type,
                    "subscriber": d.subscriber_name,
                    "attempts": d.attempts,
                    "error": d.error,
                    "failed_at": d.failed_at,
                }
                for d in self._dead_letters
            ]

    def clear(self) -> None:
        with self._lock:
            self._subscribers.clear()
            self._processed_per_subscriber.clear()
            self._history.clear()
            self._dead_letters.clear()


_DEFAULT_BUS = EventBus()


def get_event_bus() -> EventBus:
    return _DEFAULT_BUS

