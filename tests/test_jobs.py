"""Tests unitaires de PublishJobStore (mémoire et persistance SQLite)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.core.exceptions import ExternalServiceError
from app.models import FacebookPublishResponse
from app.services.jobs import PublishJobStore


@pytest.mark.asyncio
async def test_job_store_completes_and_persists_in_sqlite(tmp_path: Path) -> None:
    db = tmp_path / "jobs.db"
    store = PublishJobStore(db_path=db)

    async def ok_task() -> FacebookPublishResponse:
        return FacebookPublishResponse(post_id="123", page_id="456", detail="OK")

    job = await store.enqueue(ok_task)
    await asyncio.sleep(0.05)
    fetched = await store.get(job.job_id)
    assert fetched is not None
    assert fetched.status == "completed"
    assert fetched.result is not None
    assert fetched.result.post_id == "123"
    await store.shutdown()

    # Vérifie que le job survit à un redémarrage du store sur le même fichier SQLite
    restarted = PublishJobStore(db_path=db)
    persisted = await restarted.get(job.job_id)
    assert persisted is not None
    assert persisted.status == "completed"
    assert persisted.result is not None
    assert persisted.result.post_id == "123"
    await restarted.shutdown()


@pytest.mark.asyncio
async def test_job_store_marks_app_error_as_failed() -> None:
    store = PublishJobStore()

    async def fail_task() -> FacebookPublishResponse:
        raise ExternalServiceError("Meta down")

    job = await store.enqueue(fail_task)
    await asyncio.sleep(0.05)
    fetched = await store.get(job.job_id)
    assert fetched is not None
    assert fetched.status == "failed"
    assert fetched.error == "Meta down"
    await store.shutdown()


@pytest.mark.asyncio
async def test_job_store_rejects_invalid_job_id() -> None:
    store = PublishJobStore()
    assert await store.get("not-a-valid-id") is None
    await store.shutdown()
