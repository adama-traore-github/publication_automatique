"""Routes TikTok : publication vidéo/photo/carrousel et webhook."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from .. import models
from ..core.limits import MAX_IMAGE_BYTES, MAX_VIDEO_BYTES
from ..core.security import require_api_key
from ..dependencies import get_tiktok_service
from ..http.uploads import read_upload_limited, resolve_video_content_type
from ..services.publishing import TikTokPublishingService

# Toutes les routes TikTok exigent l'en-tête X-API-Key
router = APIRouter(
    tags=["tiktok"],
    dependencies=[Depends(require_api_key)],
)


@router.post("/publish/video", response_model=models.PublishResponse)
async def publish_video(
    request: models.PublishVideoRequest,
    service: TikTokPublishingService = Depends(get_tiktok_service),
):
    return await service.publish_video_url(request)


# Envoi binaire direct d'une vidéo locale vers TikTok (FILE_UPLOAD)
@router.post("/publish/video/upload", response_model=models.PublishResponse)
async def publish_video_upload(
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    privacy_level: models.PrivacyLevel = Form(default=models.PrivacyLevel.PRIVATE),
    service: TikTokPublishingService = Depends(get_tiktok_service),
):
    content_type = resolve_video_content_type(file)
    video_bytes = await read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo")
    return await service.publish_video_file(
        video_bytes=video_bytes,
        content_type=content_type,
        description=description,
        privacy_level=privacy_level,
    )


@router.post("/publish/carousel", response_model=models.PublishResponse)
async def publish_carousel(
    request: models.PublishCarouselRequest,
    service: TikTokPublishingService = Depends(get_tiktok_service),
):
    return await service.publish_photo_urls(request)


# Upload local puis hébergement temporaire HTTPS (TikTok impose PULL_FROM_URL pour les photos)
@router.post("/publish/photos/upload", response_model=models.PublishResponse)
async def publish_photos_upload(
    files: list[UploadFile] = File(...),
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    privacy_level: models.PrivacyLevel = Form(default=models.PrivacyLevel.PRIVATE),
    service: TikTokPublishingService = Depends(get_tiktok_service),
):
    if len(files) > models.MAX_PHOTOS_PER_POST:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {models.MAX_PHOTOS_PER_POST} images par publication.",
        )
    images_data = [
        await read_upload_limited(f, MAX_IMAGE_BYTES, f"L'image '{f.filename or 'upload'}'")
        for f in files
    ]
    return await service.publish_local_photos(
        images_data=images_data,
        title=title,
        description=description,
        privacy_level=privacy_level,
    )


# Point d'entrée générique qui redirige vers vidéo ou photo selon content_type
@router.post("/webhook")
async def handle_webhook(
    payload: models.WebhookPayload,
    service: TikTokPublishingService = Depends(get_tiktok_service),
):
    result = await service.handle_webhook(payload)
    return {
        "received": True,
        "content_type": payload.content_type,
        "result": result.model_dump(),
    }
