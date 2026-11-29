"""
Thread-safe Pub/Sub EventBus for Server-Sent Events (SSE).

Streams privacy-safe real-time notifications (`dataset_updated`, `report_verified`,
`heartbeat`) to connected frontend clients.
"""

import json
import queue
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List


class EventBus:
    """Thread-safe broadcast hub for SSE subscribers."""

    def __init__(self, max_queue_size: int = 64):
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []
        self._max_queue_size = max_queue_size

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=self._max_queue_size)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> int:
        """Broadcast an event to all active subscribers. Returns delivery count."""
        envelope = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }
        with self._lock:
            subscribers = list(self._subscribers)

        delivered = 0
        for q in subscribers:
            try:
                q.put_nowait(envelope)
                delivered += 1
            except queue.Full:
                # Drop oldest event so slow consumers don't stall publishers
                try:
                    q.get_nowait()
                    q.put_nowait(envelope)
                    delivered += 1
                except queue.Empty:
                    pass
        return delivered


def format_sse_message(event_type: str, data: Dict[str, Any]) -> bytes:
    """Encode an event dictionary into standard SSE wire format."""
    body = json.dumps(data, separators=(",", ":"))
    return f"event: {event_type}\ndata: {body}\n\n".encode("utf-8")
