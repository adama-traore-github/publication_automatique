"""Helpers HTTP partagés pour la validation et la lecture bornée d'uploads."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException, UploadFile

from ..adapters.tiktok_adapter import ALLOWED_VIDEO_CONTENT_TYPES

EXTENSION_VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
VIDEO_MIME_TO_EXT = {
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
}


def resolve_video_content_type(file: UploadFile) -> str:
    """Valide le type MIME vidéo accepté par TikTok et Meta."""
    ct = (file.content_type or "").split(";", 1)[0].strip().lower()
    if ct in ALLOWED_VIDEO_CONTENT_TYPES:
        return ct
    ext = Path(file.filename or "").suffix.lower()
    if ext in EXTENSION_VIDEO_TYPES:
        return EXTENSION_VIDEO_TYPES[ext]
    raise HTTPException(
        status_code=415,
        detail="Format vidéo non supporté. Utilise MP4, MOV ou WebM.",
    )


async def read_upload_limited(upload: UploadFile, max_bytes: int, label: str) -> bytes:
    """Lit un fichier uploadé en mémoire avec plafond strict anti-OOM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"{label} dépasse la taille maximale autorisée "
                    f"({max_bytes // (1024 * 1024)} Mo)."
                ),
            )
        chunks.append(chunk)
    return b"".join(chunks)
