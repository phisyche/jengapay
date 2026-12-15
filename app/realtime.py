"""In-process pub/sub feeding Server-Sent Events.

Events are queued on the DB session and only published AFTER the transaction commits,
so clients never hear about something that was rolled back. Single-instance by design;
for several instances replace Hub.publish with Postgres LISTEN/NOTIFY or Redis pub/sub.
"""
import asyncio, threading, time
from sqlalchemy import event
from .db import SessionLocal


class Hub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self._subs: dict[int, tuple[int, bool, asyncio.Queue]] = {}
        self._n = 0
        self._lock = threading.Lock()

    def attach(self, loop):
        self.loop = loop

    def subscribe(self, user_id: int, is_admin: bool):
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._n += 1
            sid = self._n
            self._subs[sid] = (user_id, is_admin, q)
        return sid, q

    def unsubscribe(self, sid: int):
        with self._lock:
            self._subs.pop(sid, None)

    def count(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, audience: set[int], ev: dict):
        if not self.loop:
            return
        with self._lock:
            targets = list(self._subs.values())
        for uid, is_admin, q in targets:
            if is_admin or uid in audience:
                self.loop.call_soon_threadsafe(self._put, q, ev)

    @staticmethod
    def _put(q, ev):
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            pass  # slow consumer: it will refetch on reconnect


hub = Hub()


def queue_event(db, audience, type_: str, **data):
    db.info.setdefault("events", []).append((set(audience), {"type": type_, "ts": time.time(), **data}))


@event.listens_for(SessionLocal, "after_commit")
def _flush(session):
    for aud, ev in session.info.pop("events", []):
        hub.publish(aud, ev)


@event.listens_for(SessionLocal, "after_rollback")
def _drop(session):
    session.info.pop("events", None)
