"""Adaptateur local pour le stockage temporaire d'images (ImageStorage)."""

from __future__ import annotations

import io
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageOps, UnidentifiedImageError

from ..core.exceptions import ConfigurationError, MediaValidationError
from ..core.limits import MAX_IMAGE_BYTES

# Protection anti-bombe de décompression (image très compressée mais géante en RAM)
MAX_IMAGE_PIXELS = 40_000_000
ALLOWED_INPUT_FORMATS = {"JPEG", "WEBP", "PNG"}
SAFE_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.(jpg|webp)$")
FORMAT_MIME_MAP = {
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
    "PNG": ("png", "image/png"),
}

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class LocalImageStore:
    """Valide, normalise (JPEG/WebP sans EXIF) et sert temporairement des images."""

    def __init__(
        self,
        media_dir: Path,
        public_base_url: str,
        ttl_seconds: int = 1800,
    ) -> None:
        self.media_dir = media_dir
        self.public_base_url = public_base_url.rstrip("/")
        self.ttl_seconds = max(60, min(ttl_seconds, 86400))

    def _require_public_base_url(self) -> str:
        parsed = urlparse(self.public_base_url)
        if not self.public_base_url or parsed.scheme != "https" or not parsed.netloc:
            raise ConfigurationError(
                "PUBLIC_BASE_URL doit être une URL HTTPS valide (ex. https://tiktok-ovcr.onrender.com)."
            )
        return self.public_base_url

    def cleanup_expired(self, now: float | None = None) -> int:
        if not self.media_dir.exists():
            return 0
        cutoff = (now if now is not None else time.time()) - self.ttl_seconds
        removed = 0
        root = self.media_dir.resolve()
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

    def validate(self, data: bytes, max_bytes: int = MAX_IMAGE_BYTES) -> tuple[str, str]:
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
        return FORMAT_MIME_MAP[fmt]

    def store_for_public_fetch(self, data: bytes) -> tuple[str, str]:
        """Normalise l'image (sans EXIF), l'enregistre sous UUID et renvoie son URL HTTPS."""
        base_url = self._require_public_base_url()
        _, _ = self.validate(data, MAX_IMAGE_BYTES)

        try:
            with Image.open(io.BytesIO(data)) as img:
                fmt = (img.format or "").upper()
                # Corrige l'orientation EXIF puis ré-encode (supprime aussi les métadonnées)
                img = ImageOps.exif_transpose(img)
                out_buf = io.BytesIO()
                if fmt == "WEBP":
                    if img.mode not in ("RGB", "RGBA"):
                        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                    img.save(out_buf, format="WEBP", quality=92, method=4)
                    ext = "webp"
                else:
                    # JPEG ne gère pas la transparence : on aplatit sur fond blanc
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
            raise MediaValidationError(f"Impossible de normaliser l'image: {exc}") from exc

        if len(encoded) > MAX_IMAGE_BYTES:
            raise MediaValidationError("Image convertie supérieure à 20 Mo (limite TikTok).")

        self.cleanup_expired()
        self.media_dir.mkdir(parents=True, exist_ok=True)
        root = self.media_dir.resolve()
        # Vérifie que le chemin résolu reste bien dans media_dir (anti path traversal)
        filename = f"{uuid.uuid4().hex}.{ext}"
        dest = (root / filename).resolve()
        if dest.parent != root:
            raise MediaValidationError("Chemin de stockage invalide.")

        dest.write_bytes(encoded)
        return filename, f"{base_url}/media/{filename}"

    def resolve(self, filename: str) -> Path | None:
        """Retourne le chemin disque sécurisé d'une image temporaire encore valide."""
        if not SAFE_FILENAME_RE.match(filename):
            return None
        self.cleanup_expired()
        if not self.media_dir.exists():
            return None
        root = self.media_dir.resolve()
        candidate = (root / filename).resolve()
        if candidate.parent != root or not candidate.is_file():
            return None
        return candidate
