"""Services de publication TikTok.

Les fonctions sont réexportées ici pour que ``from app.services import
publish_video`` fonctionne aussi bien depuis ``main`` que depuis les tests.
"""

from .publisher import (
    publish_carousel,
    publish_photos_from_bytes,
    publish_video,
    publish_video_file,
)

__all__ = [
    "publish_carousel",
    "publish_photos_from_bytes",
    "publish_video",
    "publish_video_file",
]
