"""Logique de publication vers TikTok.

Deux flux :
- Vidéo : URL -> POST /v2/post/publish/video/init/ (PULL_FROM_URL)
- Carrousel : POST /v2/post/publish/content/init/ avec media_type=PHOTO

Docs TikTok Content Posting API :
https://developers.tiktok.com/doc/content-posting-api-get-started
"""

from typing import Any

from ..models import PublishCarouselRequest, PublishVideoRequest
from ..tiktok_client import TikTokClient


def _build_caption(title: str | None, description: str | None) -> str:
    """Construit la légende finale à partir du titre et de la description."""
    parts = [p for p in (title, description) if p]
    return "\n\n".join(parts)


async def publish_video(
    request: PublishVideoRequest, client: TikTokClient
) -> dict[str, Any]:
    """Publie une vidéo à partir d'une URL publique.

    Endpoint: POST /v2/post/publish/video/init/
    """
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
    data = await client._request(
        "POST", "/post/publish/video/init/", json=payload
    )
    publish_data = data.get("data", {})
    return {
        "publish_id": publish_data.get("publish_id"),
        "status": publish_data.get("status", "unknown"),
        "detail": "Vidéo soumise à TikTok",
    }


async def publish_carousel(
    request: PublishCarouselRequest, client: TikTokClient
) -> dict[str, Any]:
    """Publie un carrousel d'images (1 à 35) à partir d'URLs publiques.

    Endpoint: POST /v2/post/publish/content/init/
    """
    payload = {
        "post_info": {
            "title": _build_caption(request.title, request.description),
            # "description" est en fait "title" côté TikTok
            "privacy_level": request.privacy_level.value,
        },
        "source_info": {
            "source": "PULL_FROM_URL",
            "photo_cover_index": 0,
            "photo_images": [str(url) for url in request.images],
        },
        "post_mode": "DIRECT_POST",
        "media_type": "PHOTO",
    }
    data = await client._request(
        "POST", "/post/publish/content/init/", json=payload
    )
    publish_data = data.get("data", {})
    return {
        "publish_id": publish_data.get("publish_id"),
        "status": publish_data.get("status", "unknown"),
        "detail": "Carrousel soumis à TikTok",
    }
