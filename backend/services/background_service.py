"""Background analysis: the customer never waits for the model.

Before this module, a widget POST stored the message and then called the
provider inline, so the visitor's browser waited up to 20 seconds (plus a
retry) for a free model to answer. Two problems with that:

* the customer sees a spinner because *our* supplier is slow;
* a slow provider turns into a slow request, and a slow request holds a
  database connection.

Now the message is stored immediately and analysis is queued. ``inline`` stays
as the default for tests and for the simplest deployment; ``thread`` is what
``ANALYZE_INLINE=0`` turns on.

The queue is one in-process worker thread with a job queue. It is deliberately
small: one deployment, one process. Behind gunicorn with several workers this
must become Redis/RQ or Celery, and the call sites would not change because
everything goes through ``submit``.
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)


@dataclass
class Job:
    conversation_id: int
    tenant_id: int
    body: str


class BackgroundAnalyzer:
    """A single worker thread that drains a job queue then commits."""

    def __init__(self, app, worker, *, queue_size: int = 500):
        self.app = app
        self.worker = worker
        self.queue: queue.Queue[Job] = queue.Queue(maxsize=queue_size)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.processed = 0
        self.failed = 0

    # -- lifecycle ---------------------------------------------------------- #
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._loop, name="escalateiq-analyzer", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    # -- work --------------------------------------------------------------- #
    def submit(self, conversation_id: int, tenant_id: int, body: str) -> bool:
        """Queue one message. Returns False when the queue is full.

        A full queue is not an error the customer should see: the message is
        already stored, and the rules pass will catch it on the next message.
        """
        try:
            self.queue.put_nowait(Job(conversation_id, tenant_id, body))
            return True
        except queue.Full:
            log.warning("analysis queue full, dropping job for %s", conversation_id)
            return False

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self._run(job)
                self.processed += 1
            except Exception:  # pragma: no cover - a bad job must not kill the loop
                self.failed += 1
                log.exception("analysis job failed for conversation %s", job.conversation_id)
            finally:
                self.queue.task_done()

    def _run(self, job: Job) -> None:
        with self.app.app_context():
            from models import Conversation, Message
            from services import conversation_service

            conversation = Conversation.query.get(job.conversation_id)
            if conversation is None:
                return
            message = (
                Message.query.filter_by(conversation_id=conversation.id)
                .order_by(Message.id.desc())
                .first()
            )
            if message is None:
                return
            conversation_service.analyze_existing_message(
                conversation, message, worker=self.worker
            )

    # -- introspection (used by the model lab / health view) ---------------- #
    def stats(self) -> dict:
        return {
            "mode": "thread",
            "queued": self.queue.qsize(),
            "processed": self.processed,
            "failed": self.failed,
            "running": bool(self._thread and self._thread.is_alive()),
        }


class InlineAnalyzer:
    """Runs the analysis in the request; the default for tests."""

    def __init__(self, worker, runner: Callable | None = None):
        self.worker = worker
        self.runner = runner

    def submit(self, conversation_id: int, tenant_id: int, body: str) -> bool:
        if self.runner is not None:
            self.runner(conversation_id, tenant_id, body)
        return True

    def stats(self) -> dict:
        return {"mode": "inline", "queued": 0, "processed": 0, "failed": 0, "running": True}
