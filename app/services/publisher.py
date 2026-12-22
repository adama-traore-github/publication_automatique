"""Logique de publication vers TikTok.

Flux supportés :
- Vidéo par URL : POST /v2/post/publish/video/init/ (PULL_FROM_URL)
- Vidéo locale : POST /v2/post/publish/video/init/ (FILE_UPLOAD) + PUT binaire
- Image unique / Carrousel (1 à 35 photos) :
  POST /v2/post/publish/content/init/ (media_type=PHOTO, PULL_FROM_URL)
  TikTok n'accepte pas FILE_UPLOAD pour les photos : les fichiers locaux
  sont exposés temporairement sur PUBLIC_BASE_URL (domaine vérifié).
"""

from typing import Any

from ..media_store import store_image_bytes
from ..models import (
    MAX_PHOTO_DESCRIPTION_UTF16,
    MAX_PHOTO_TITLE_UTF16,
    MAX_PHOTOS_PER_POST,
    MAX_VIDEO_TITLE_UTF16,
    PrivacyLevel,
    PublishCarouselRequest,
    PublishVideoRequest,
    validate_utf16_limit,
)
from ..tiktok_client import TikTokApiError, TikTokClient, compute_video_chunks

ALLOWED_VIDEO_CONTENT_TYPES = {
    "video/mp4",
    "video/quicktime",
    "video/webm",
}
MAX_VIDEO_BYTES = 200 * 1024 * 1024  # 200 Mo de garde-fou mémoire côté Render


async def publish_video(
    request: PublishVideoRequest, client: TikTokClient
) -> dict[str, Any]:
    """Publie une vidéo à partir d'une URL publique vérifiée."""
    payload = {
        "post_info": {
            "title": request.description or "",
            "privacy_level": request.privacy_level.value,
        },
        "source_info": {
            "source": "PULL_FROM_URL",
            "video_url": str(request.video_url),
        },
    }
    data = await client._request("POST", "/post/publish/video/init/", json=payload)
    publish_data = data.get("data", {})
    return {
        "publish_id": publish_data.get("publish_id"),
        "status": publish_data.get("status", "unknown"),
        "detail": "Vidéo soumise à TikTok (PULL_FROM_URL)",
    }


async def publish_video_file(
    video_bytes: bytes,
    content_type: str,
    description: str | None,
    privacy_level: PrivacyLevel,
    client: TikTokClient,
) -> dict[str, Any]:
    """Publie une vidéo envoyée en binaire depuis le local via TikTok FILE_UPLOAD."""
    if not video_bytes:
        raise TikTokApiError("Fichier vidéo vide.")
    if len(video_bytes) > MAX_VIDEO_BYTES:
        raise TikTokApiError("Vidéo trop volumineuse (max 200 Mo).")
    if content_type not in ALLOWED_VIDEO_CONTENT_TYPES:
        raise TikTokApiError(
            f"Content-Type vidéo non supporté ({content_type}). Utilise mp4, mov ou webm."
        )
    validate_utf16_limit(description, MAX_VIDEO_TITLE_UTF16, "description")

    video_size = len(video_bytes)
    chunk_size, total_chunk_count = compute_video_chunks(video_size)

    payload = {
        "post_info": {
            "title": description or "",
            "privacy_level": privacy_level.value,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunk_count,
        },
    }
    data = await client._request("POST", "/post/publish/video/init/", json=payload)
    publish_data = data.get("data", {})
    upload_url = publish_data.get("upload_url")
    if not upload_url:
        raise TikTokApiError("TikTok n'a pas retourné d'upload_url pour FILE_UPLOAD.")

    await client.upload_video_bytes(
        upload_url=upload_url,
        video_bytes=video_bytes,
        content_type=content_type,
        chunk_size=chunk_size,
        total_chunk_count=total_chunk_count,
    )
    return {
        "publish_id": publish_data.get("publish_id"),
        "status": publish_data.get("status", "UPLOADED"),
        "detail": "Vidéo uploadée et soumise à TikTok (FILE_UPLOAD)",
    }


async def publish_carousel(
    request: PublishCarouselRequest, client: TikTokClient
) -> dict[str, Any]:
    """Publie une image unique ou un carrousel (1 à 35) depuis des URLs vérifiées."""
    post_info: dict[str, Any] = {
        "privacy_level": request.privacy_level.value,
    }
    if request.title:
        post_info["title"] = request.title
    if request.description:
        post_info["description"] = request.description

    payload = {
        "post_info": post_info,
        "source_info": {
            "source": "PULL_FROM_URL",
            "photo_cover_index": 0,
            "photo_images": [str(url) for url in request.images],
        },
        "post_mode": "DIRECT_POST",
        "media_type": "PHOTO",
    }
    data = await client._request("POST", "/post/publish/content/init/", json=payload)
    publish_data = data.get("data", {})
    count = len(request.images)
    label = "Image unique" if count == 1 else f"Carrousel ({count} images)"
    return {
        "publish_id": publish_data.get("publish_id"),
        "status": publish_data.get("status", "unknown"),
        "detail": f"{label} soumis à TikTok",
    }


async def publish_photos_from_bytes(
    images_data: list[bytes],
    title: str | None,
    description: str | None,
    privacy_level: PrivacyLevel,
    client: TikTokClient,
) -> dict[str, Any]:
    """Stocke temporairement des images locales sur le domaine vérifié puis publie."""
    if not images_data:
        raise TikTokApiError("Aucune image fournie.")
    if len(images_data) > MAX_PHOTOS_PER_POST:
        raise TikTokApiError(f"Maximum {MAX_PHOTOS_PER_POST} images par publication.")
    validate_utf16_limit(title, MAX_PHOTO_TITLE_UTF16, "title")
    validate_utf16_limit(description, MAX_PHOTO_DESCRIPTION_UTF16, "description")

    public_urls = [store_image_bytes(raw)[1] for raw in images_data]
    request = PublishCarouselRequest(
        images=public_urls,
        title=title,
        description=description,
        privacy_level=privacy_level,
    )
    return await publish_carousel(request, client)
