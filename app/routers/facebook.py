"""Routes Facebook Pages (Meta Graph API)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from .. import models
from ..adapters.facebook_adapter import MAX_FB_CAROUSEL_PHOTOS, MAX_FB_PHOTO_BYTES
from ..adapters.tiktok_adapter import MAX_VIDEO_BYTES
from ..core.security import require_api_key
from ..dependencies import get_facebook_adapter, get_image_storage
from ..ports.publisher import (
    ImageStorage,
    PageDirectory,
    SocialPhotosPublisher,
    SocialReelPublisher,
    SocialStoryPublisher,
    SocialTextPublisher,
    SocialVideoPublisher,
)
from .uploads import VIDEO_MIME_TO_EXT, read_upload_limited, resolve_video_content_type

router = APIRouter(
    prefix="/facebook",
    tags=["facebook"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/pages", response_model=list[models.FacebookPageInfo])
async def list_pages(directory: PageDirectory = Depends(get_facebook_adapter)):
    return await directory.list_pages()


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


@router.post("/publish/video/upload", response_model=models.FacebookPublishResponse)
async def publish_video(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    thumbnail: UploadFile | None = File(default=None),
    scheduled_publish_time: int | None = Form(default=None),
    page_id: str | None = Form(default=None),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialVideoPublisher = Depends(get_facebook_adapter),
):
    content_type = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo")
    ext = VIDEO_MIME_TO_EXT[content_type]
    thumb_payload = await _read_fb_thumbnail(thumbnail, storage)
    return await publisher.publish_video(
        video_bytes=video_bytes,
        filename=f"video.{ext}",
        content_type=content_type,
        title=title,
        description=description,
        thumbnail=thumb_payload,
        scheduled_publish_time=scheduled_publish_time,
        page_id=page_id,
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


@router.post("/publish/story/video", response_model=models.FacebookPublishResponse)
async def publish_video_story(
    file: UploadFile = File(...),
    page_id: str | None = Form(default=None),
    publisher: SocialStoryPublisher = Depends(get_facebook_adapter),
):
    _ = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo story")
    return await publisher.publish_video_story(video_bytes, page_id=page_id)


@router.post("/publish/reel", response_model=models.FacebookPublishResponse)
async def publish_reel(
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    thumbnail: UploadFile | None = File(default=None),
    draft: bool = Form(default=False),
    scheduled_publish_time: int | None = Form(default=None),
    page_id: str | None = Form(default=None),
    storage: ImageStorage = Depends(get_image_storage),
    publisher: SocialReelPublisher = Depends(get_facebook_adapter),
):
    _ = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "Le Reel")
    thumb_payload = await _read_fb_thumbnail(thumbnail, storage)
    return await publisher.publish_reel(
        video_bytes,
        description=description,
        thumbnail=thumb_payload,
        draft=draft,
        scheduled_publish_time=scheduled_publish_time,
        page_id=page_id,
    )
