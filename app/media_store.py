"""Stockage temporaire sécurisé des images pour TikTok PULL_FROM_URL.

TikTok n'accepte pas FILE_UPLOAD pour media_type="PHOTO" : les images
uploadées depuis le local sont validées, converties en JPEG si besoin,
servies sous un nom UUID aléatoire puis purgées automatiquement après TTL.
"""

from __future__ import annotations

import io
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageOps, UnidentifiedImageError

MEDIA_DIR = Path(__file__).resolve().parent.parent / "tmp_media"
MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 Mo (limite TikTok Photo API)
MAX_IMAGE_PIXELS = 40_000_000  # Protection anti-bombe de décompression
ALLOWED_INPUT_FORMATS = {"JPEG", "WEBP", "PNG"}
SAFE_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.(jpg|webp)$")
DEFAULT_TTL_SECONDS = 1800

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class MediaValidationError(ValueError):
    """Erreur levée lorsqu'un fichier média est invalide ou refusé."""


def get_public_base_url() -> str:
    """Retourne l'URL publique vérifiée (sans slash final)."""
    raw = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not raw:
        raise MediaValidationError(
            "PUBLIC_BASE_URL manquant. Définis l'URL HTTPS vérifiée dans les variables d'environnement."
        )
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.netloc:
        raise MediaValidationError(
            "PUBLIC_BASE_URL doit être une URL HTTPS valide (ex. https://tiktok-ovcr.onrender.com)."
        )
    return raw


def _get_ttl_seconds() -> int:
    raw = os.getenv("MEDIA_TTL_SECONDS", str(DEFAULT_TTL_SECONDS)).strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_TTL_SECONDS
    return max(60, min(value, 86400))


def _ensure_media_dir() -> Path:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    return MEDIA_DIR.resolve()


def cleanup_expired_media(now: float | None = None) -> int:
    """Supprime les fichiers temporaires plus vieux que MEDIA_TTL_SECONDS."""
    if not MEDIA_DIR.exists():
        return 0
    cutoff = (now if now is not None else time.time()) - _get_ttl_seconds()
    removed = 0
    root = MEDIA_DIR.resolve()
    for entry in root.iterdir():
        if not entry.is_file() or not SAFE_FILENAME_RE.match(entry.name):
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def store_image_bytes(data: bytes) -> tuple[str, str]:
    """Valide, normalise (JPEG/WebP, EXIF retiré) et stocke une image.

    Retourne `(filename, public_url)`.
    """
    if not data:
        raise MediaValidationError("Fichier image vide.")
    if len(data) > MAX_IMAGE_BYTES:
        raise MediaValidationError("Image trop volumineuse (max 20 Mo par image).")

    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_INPUT_FORMATS:
                raise MediaValidationError(
                    f"Format d'image non supporté ({fmt or 'inconnu'}). Utilise JPEG, WebP ou PNG."
                )
            probe.verify()

        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            out_buf = io.BytesIO()
            if fmt == "WEBP" and len(data) <= MAX_IMAGE_BYTES:
                # Ré-encode proprement pour supprimer les métadonnées EXIF
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                img.save(out_buf, format="WEBP", quality=92, method=4)
                ext = "webp"
            else:
                # TikTok exige JPEG/WebP : convertit PNG (et ré-encode JPEG) sans EXIF
                if img.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                img.save(out_buf, format="JPEG", quality=92, optimize=True)
                ext = "jpg"
            encoded = out_buf.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise MediaValidationError(f"Fichier image corrompu ou invalide: {exc}") from exc

    if len(encoded) > MAX_IMAGE_BYTES:
        raise MediaValidationError(
            "Image convertie supérieure à 20 Mo (limite TikTok)."
        )

    cleanup_expired_media()
    root = _ensure_media_dir()
    filename = f"{uuid.uuid4().hex}.{ext}"
    dest = (root / filename).resolve()
    if dest.parent != root:
        raise MediaValidationError("Chemin de stockage invalide.")

    dest.write_bytes(encoded)
    public_url = f"{get_public_base_url()}/media/{filename}"
    return filename, public_url


def validate_image_bytes(data: bytes, max_bytes: int = MAX_IMAGE_BYTES) -> tuple[str, str]:
    """Vérifie le format réel d'une image via Pillow. Retourne `(ext, content_type)`."""
    if not data:
        raise MediaValidationError("Fichier image vide.")
    if len(data) > max_bytes:
        raise MediaValidationError(
            f"Image trop volumineuse (max {max_bytes // (1024 * 1024)} Mo)."
        )
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_INPUT_FORMATS:
                raise MediaValidationError(
                    f"Format d'image non supporté ({fmt or 'inconnu'}). Utilise JPEG, WebP ou PNG."
                )
            probe.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise MediaValidationError(f"Fichier image corrompu ou invalide: {exc}") from exc

    mapping = {
        "JPEG": ("jpg", "image/jpeg"),
        "WEBP": ("webp", "image/webp"),
        "PNG": ("png", "image/png"),
    }
    return mapping[fmt]


def resolve_media_path(filename: str) -> Path | None:
    """Résout de façon sûre le chemin d'un fichier média temporaire."""
    if not SAFE_FILENAME_RE.match(filename):
        return None
    cleanup_expired_media()
    if not MEDIA_DIR.exists():
        return None
    root = MEDIA_DIR.resolve()
    candidate = (root / filename).resolve()
    if candidate.parent != root or not candidate.is_file():
        return None
    return candidate
