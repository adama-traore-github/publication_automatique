"""Limites médias et types MIME partagés entre routeurs, helpers HTTP et adaptateurs.

Centraliser ces constantes dans `core/` évite que la couche HTTP (`routers/`, `http/`)
n'importe des détails internes depuis les adaptateurs (`adapters/`).
"""

from __future__ import annotations

# Taille maximale d'une image destinée à TikTok Photo API (20 Mo)
MAX_IMAGE_BYTES = 20 * 1024 * 1024

# Taille maximale d'une vidéo uploadée vers TikTok ou Meta (200 Mo)
MAX_VIDEO_BYTES = 200 * 1024 * 1024

# Formats vidéo acceptés par TikTok et Meta
ALLOWED_VIDEO_CONTENT_TYPES: frozenset[str] = frozenset(
    {"video/mp4", "video/quicktime", "video/webm"}
)

# Limites spécifiques aux Pages Facebook (Meta Graph API)
MAX_FB_PHOTO_BYTES = 10 * 1024 * 1024
MAX_FB_CAROUSEL_PHOTOS = 10
