"""AI layer — the only package allowed to talk to a model provider.

Deliberately separate from ``backend/``:

* ``prompts.py``   versioned prompt text
* ``contract.py``  the JSON contract every answer must satisfy
* ``provider.py``  transport, retries, call accounting
* ``worker.py``    the orchestration the API calls, plus deterministic fallbacks

Run it in-process (default) or as a separate worker later; the API only depends
on ``worker.AnalysisWorker.analyse`` returning a ``WorkerResult``.
"""

from .contract import ContractError
from .prompts import PROMPTS, SYSTEM
from .provider import CallReport, ModelClient, ModelRejected, ModelUnavailable
from .worker import AnalysisWorker, WorkerResult, fallback_replies

__all__ = [
    "AnalysisWorker",
    "CallReport",
    "ContractError",
    "ModelClient",
    "ModelRejected",
    "ModelUnavailable",
    "PROMPTS",
    "SYSTEM",
    "WorkerResult",
    "fallback_replies",
]
