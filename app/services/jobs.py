"""Gestionnaire léger de jobs asynchrones en mémoire pour les uploads vidéo."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from ..core.exceptions import AppError
from ..models import FacebookPublishResponse

logger = logging.getLogger(__name__)

JobStatus = Literal["pending", "running", "completed", "failed"]
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
DEFAULT_MAX_CONCURRENT_JOBS = 2
DEFAULT_MAX_JOBS = 100
DEFAULT_JOB_TTL_SECONDS = 3600


@dataclass(slots=True)
class PublishJob:
    """Métadonnées d'un job de publication (ne stocke jamais les octets médias)."""

    job_id: str
    status: JobStatus
    created_at: float
    updated_at: float
    result: FacebookPublishResponse | None = None
    error: str | None = None


class PublishJobStore:
    """File d'exécution bornée en mémoire (mono-worker, TTL automatique)."""

    def __init__(
        self,
        *,
        max_concurrent: int = DEFAULT_MAX_CONCURRENT_JOBS,
        max_jobs: int = DEFAULT_MAX_JOBS,
        ttl_seconds: int = DEFAULT_JOB_TTL_SECONDS,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent))
        self._max_jobs = max(1, max_jobs)
        self._ttl_seconds = max(60, ttl_seconds)
        self._lock = asyncio.Lock()
        self._jobs: dict[str, PublishJob] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def _prune_locked(self, now: float) -> None:
        """Supprime les jobs terminés expirés puis les plus anciens si le plafond est atteint."""
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job.status in ("completed", "failed")
            and (now - job.updated_at) > self._ttl_seconds
        ]
        for job_id in expired:
            del self._jobs[job_id]

        if len(self._jobs) < self._max_jobs:
            return
        finished = sorted(
            (job for job in self._jobs.values() if job.status in ("completed", "failed")),
            key=lambda j: j.updated_at,
        )
        overflow = len(self._jobs) - self._max_jobs + 1
        for job in finished[:overflow]:
            self._jobs.pop(job.job_id, None)

    async def enqueue(
        self,
        coro_factory: Callable[[], Awaitable[FacebookPublishResponse]],
    ) -> PublishJob:
        """Enregistre un job et démarre son exécution bornée en arrière-plan."""
        now = time.time()
        async with self._lock:
            self._prune_locked(now)
            if len(self._jobs) >= self._max_jobs:
                raise RuntimeError("File de jobs saturée, réessaie plus tard.")
            job = PublishJob(
                job_id=uuid.uuid4().hex,
                status="pending",
                created_at=now,
                updated_at=now,
            )
            self._jobs[job.job_id] = job

        # Conserve une référence forte sur la tâche pour éviter qu'elle ne soit détruite par le GC
        task = asyncio.create_task(self._run(job.job_id, coro_factory))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def _run(
        self,
        job_id: str,
        coro_factory: Callable[[], Awaitable[FacebookPublishResponse]],
    ) -> None:
        async with self._semaphore:
            await self._set_state(job_id, status="running")
            try:
                result = await coro_factory()
            except asyncio.CancelledError:
                await self._set_state(
                    job_id,
                    status="failed",
                    error="Job annulé suite à l'arrêt du serveur.",
                )
                raise
            except AppError as exc:
                await self._set_state(job_id, status="failed", error=str(exc))
            except Exception as exc:
                # Log sans traceback pour éviter d'exposer d'éventuels secrets dans les logs serveur
                logger.error("Erreur inattendue dans le job %s: %s", job_id, exc.__class__.__name__)
                await self._set_state(
                    job_id,
                    status="failed",
                    error="Erreur interne pendant la publication.",
                )
            else:
                await self._set_state(job_id, status="completed", result=result)

    async def _set_state(
        self,
        job_id: str,
        *,
        status: JobStatus,
        result: FacebookPublishResponse | None = None,
        error: str | None = None,
    ) -> None:
        async with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = status
            job.updated_at = time.time()
            job.result = result
            job.error = error

    async def get(self, job_id: str) -> PublishJob | None:
        """Retourne l'état d'un job ou None si l'identifiant est invalide/expiré."""
        if not JOB_ID_RE.match(job_id):
            return None
        async with self._lock:
            self._prune_locked(time.time())
            return self._jobs.get(job_id)

    async def shutdown(self) -> None:
        """Annule proprement les tâches actives lors de l'arrêt de l'application."""
        if not self._tasks:
            return
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
