"""Core HR event publisher helper."""

from __future__ import annotations

from typing import Any

from platform_shared.event_bus import EventBus, EventEnvelope, get_event_bus


class CoreHrEventPublisher:
    def __init__(self, bus: EventBus | None = None) -> None:
        self.bus = bus or get_event_bus()

    def publish(self, event: EventEnvelope) -> dict[str, Any]:
        return self.bus.publish(event)

