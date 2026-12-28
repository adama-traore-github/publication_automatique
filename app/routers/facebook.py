"""Routes Facebook Pages (Meta Graph API)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse

from .. import models
from ..core.limits import MAX_FB_CAROUSEL_PHOTOS, MAX_FB_PHOTO_BYTES, MAX_VIDEO_BYTES
from ..core.security import require_api_key
from ..dependencies import get_facebook_adapter, get_image_storage, get_job_store
from ..http.uploads import VIDEO_MIME_TO_EXT, read_upload_limited, resolve_video_content_type
from ..ports.publisher import (
    ImageStorage,
    PageDirectory,
    SocialInsightsReader,
    SocialPhotosPublisher,
    SocialPostManager,
    SocialReelPublisher,
    SocialStoryPublisher,
    SocialTextPublisher,
    SocialVideoPublisher,
)
from ..services.jobs import PublishJobStore

# Toutes les routes /facebook/* exigent l'en-tête X-API-Key
router = APIRouter(
    prefix="/facebook",
    tags=["facebook"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/pages", response_model=list[models.FacebookPageInfo])
async def list_pages(directory: PageDirectory = Depends(get_facebook_adapter)):
    return await directory.list_pages()


@router.get("/token-check", response_model=models.FacebookTokenCheckResponse)
async def check_token(directory: PageDirectory = Depends(get_facebook_adapter)):
    return await directory.check_token()


@router.post("/publish/text", response_model=models.FacebookPublishResponse)
async def publish_text(
    request: models.FacebookTextRequest,
    publisher: SocialTextPublisher = Depends(get_facebook_adapter),
):
    return await publisher.publish_text(
        message=request.message,
        link=str(request.link) if request.link else None,
        scheduled_publish_time=request.scheduled_publish_time,
        page_id=request.page_id,
    )


@router.post("/publish/photos/upload", response_model=models.FacebookPublishResponse)
async def publish_photos(
    files: list[UploadFile] = File(...),
    caption: str | None = Form(default=None),
    scheduled_publish_time: int | None = Form(default=None),
    page_id: str | None = Form(default=None),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialPhotosPublisher = Depends(get_facebook_adapter),
):
    if len(files) > MAX_FB_CAROUSEL_PHOTOS:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {MAX_FB_CAROUSEL_PHOTOS} images par post Facebook.",
        )
    prepared: list[tuple[bytes, str, str]] = []
    for idx, f in enumerate(files, start=1):
        raw = await read_upload_limited(
            f, MAX_FB_PHOTO_BYTES, f"L'image '{f.filename or f'photo_{idx}'}'"
        )
        ext, mime = storage.validate(raw, MAX_FB_PHOTO_BYTES)
        prepared.append((raw, f"photo_{idx}.{ext}", mime))
    return await publisher.publish_photos(
        prepared,
        caption=caption,
        scheduled_publish_time=scheduled_publish_time,
        page_id=page_id,
    )


async def _read_fb_thumbnail(
    thumbnail: UploadFile | None,
    storage: ImageStorage,
) -> tuple[bytes, str, str] | None:
    """Lit et valide une miniature Facebook optionnelle (JPEG/PNG <= 10 Mo)."""
    if thumbnail is None or not thumbnail.filename:
        return None
    thumb_bytes = await read_upload_limited(
        thumbnail, MAX_FB_PHOTO_BYTES, "La miniature"
    )
    thumb_ext, thumb_mime = storage.validate(thumb_bytes, MAX_FB_PHOTO_BYTES)
    if thumb_mime not in ("image/jpeg", "image/png"):
        raise HTTPException(
            status_code=422,
            detail="Miniature Facebook : format JPEG ou PNG requis.",
        )
    return (thumb_bytes, f"thumb.{thumb_ext}", thumb_mime)


def _validate_schedule_before_enqueue(
    scheduled_publish_time: int | None,
    *,
    draft: bool = False,
) -> None:
    """Rejette immédiatement les dates invalides avant d'accepter un job asynchrone."""
    if draft and scheduled_publish_time is not None:
        raise HTTPException(
            status_code=422,
            detail="Impossible de combiner 'draft=true' et 'scheduled_publish_time'.",
        )
    if scheduled_publish_time is not None:
        try:
            models.validate_fb_schedule_time(scheduled_publish_time)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _dispatch_publish(
    async_mode: bool,
    job_store: PublishJobStore,
    coro_factory: Callable[[], Awaitable[models.FacebookPublishResponse]],
) -> models.FacebookPublishResponse | JSONResponse:
    """Exécute directement (200) ou délègue en arrière-plan (202) selon `async_mode`."""
    if not async_mode:
        return await coro_factory()
    try:
        job = await job_store.enqueue(coro_factory)
    except RuntimeError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    accepted = models.PublishJobAcceptedResponse(
        job_id=job.job_id,
        status=job.status,
        status_url=f"/facebook/jobs/{job.job_id}",
    )
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.get("/jobs/{job_id}", response_model=models.PublishJobStatusResponse)
async def get_publish_job(
    job_id: str,
    job_store: PublishJobStore = Depends(get_job_store),
):
    job = await job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job introuvable ou expiré.")
    return models.PublishJobStatusResponse(
        job_id=job.job_id,
        status=job.status,
        created_at=job.created_at,
        updated_at=job.updated_at,
        result=job.result,
        error=job.error,
    )


@router.post(
    "/publish/video/upload",
    response_model=models.FacebookPublishResponse | models.PublishJobAcceptedResponse,
    responses={202: {"model": models.PublishJobAcceptedResponse}},
)
async def publish_video(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    thumbnail: UploadFile | None = File(default=None),
    scheduled_publish_time: int | None = Form(default=None),
    page_id: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialVideoPublisher = Depends(get_facebook_adapter),
    job_store: PublishJobStore = Depends(get_job_store),
):
    _validate_schedule_before_enqueue(scheduled_publish_time)
    content_type = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo")
    ext = VIDEO_MIME_TO_EXT[content_type]
    thumb_payload = await _read_fb_thumbnail(thumbnail, storage)
    return await _dispatch_publish(
        async_mode,
        job_store,
        lambda: publisher.publish_video(
            video_bytes=video_bytes,
            filename=f"video.{ext}",
            content_type=content_type,
            title=title,
            description=description,
            thumbnail=thumb_payload,
            scheduled_publish_time=scheduled_publish_time,
            page_id=page_id,
        ),
    )


@router.post("/publish/story/photo", response_model=models.FacebookPublishResponse)
async def publish_photo_story(
    file: UploadFile = File(...),
    page_id: str | None = Form(default=None),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialStoryPublisher = Depends(get_facebook_adapter),
):
    raw = await read_upload_limited(file, MAX_FB_PHOTO_BYTES, "La photo story")
    ext, mime = storage.validate(raw, MAX_FB_PHOTO_BYTES)
    return await publisher.publish_photo_story(
        raw, f"story.{ext}", mime, page_id=page_id
    )


@router.post(
    "/publish/story/video",
    response_model=models.FacebookPublishResponse | models.PublishJobAcceptedResponse,
    responses={202: {"model": models.PublishJobAcceptedResponse}},
)
async def publish_video_story(
    file: UploadFile = File(...),
    page_id: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    publisher: SocialStoryPublisher = Depends(get_facebook_adapter),
    job_store: PublishJobStore = Depends(get_job_store),
):
    _ = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo story")
    return await _dispatch_publish(
        async_mode,
        job_store,
        lambda: publisher.publish_video_story(video_bytes, page_id=page_id),
    )


@router.post(
    "/publish/reel",
    response_model=models.FacebookPublishResponse | models.PublishJobAcceptedResponse,
    responses={202: {"model": models.PublishJobAcceptedResponse}},
)
async def publish_reel(
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    thumbnail: UploadFile | None = File(default=None),
    draft: bool = Form(default=False),
    scheduled_publish_time: int | None = Form(default=None),
    page_id: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialReelPublisher = Depends(get_facebook_adapter),
    job_store: PublishJobStore = Depends(get_job_store),
):
    _validate_schedule_before_enqueue(scheduled_publish_time, draft=draft)
    _ = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "Le Reel")
    thumb_payload = await _read_fb_thumbnail(thumbnail, storage)
    return await _dispatch_publish(
        async_mode,
        job_store,
        lambda: publisher.publish_reel(
            video_bytes,
            description=description,
            thumbnail=thumb_payload,
            draft=draft,
            scheduled_publish_time=scheduled_publish_time,
            page_id=page_id,
        ),
    )


@router.patch("/posts/{post_id}", response_model=models.FacebookPublishResponse)
async def update_post(
    post_id: str,
    request: models.FacebookUpdatePostRequest,
    manager: SocialPostManager = Depends(get_facebook_adapter),
):
    return await manager.update_post_message(
        post_id=post_id,
        message=request.message,
        page_id=request.page_id,
    )


@router.delete("/posts/{post_id}", response_model=models.FacebookPublishResponse)
async def delete_post(
    post_id: str,
    page_id: str | None = Query(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique ou alias (déduit du préfixe de post_id si absent)",
    ),
    manager: SocialPostManager = Depends(get_facebook_adapter),
):
    return await manager.delete_post(post_id=post_id, page_id=page_id)


@router.get("/insights", response_model=models.FacebookPageInsightsResponse)
async def get_page_insights(
    days: int = Query(
        default=14,
        ge=1,
        le=90,
        description="Nombre de jours d'historique quotidien (1 à 90)",
    ),
    page_id: str | None = Query(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique de la Page ou alias (défaut : FB_PAGE_ID)",
    ),
    reader: SocialInsightsReader = Depends(get_facebook_adapter),
):
    return await reader.get_page_insights(days=days, page_id=page_id)


@router.get("/reels", response_model=list[models.FacebookReelSummary])
async def list_reels(
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Nombre maximal de Reels retournés (1 à 100)",
    ),
    page_id: str | None = Query(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique de la Page ou alias (défaut : FB_PAGE_ID)",
    ),
    reader: SocialInsightsReader = Depends(get_facebook_adapter),
):
    return await reader.list_reels(limit=limit, page_id=page_id)


@router.get(
    "/reels/{video_id}/insights",
    response_model=models.FacebookReelInsightsResponse,
)
async def get_reel_insights(
    video_id: str,
    page_id: str | None = Query(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique de la Page ou alias (défaut : FB_PAGE_ID)",
    ),
    reader: SocialInsightsReader = Depends(get_facebook_adapter),
):
    return await reader.get_reel_insights(video_id=video_id, page_id=page_id)
