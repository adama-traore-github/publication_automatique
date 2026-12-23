"""Adaptateurs TikTok Content Posting API & OAuth v2."""

from __future__ import annotations

from typing import Any

import httpx

from ..core.exceptions import ConfigurationError, ExternalServiceError, MediaValidationError
from ..core.limits import ALLOWED_VIDEO_CONTENT_TYPES, MAX_VIDEO_BYTES
from ..models import (
    MAX_VIDEO_TITLE_UTF16,
    PrivacyLevel,
    PublishCarouselRequest,
    PublishResponse,
    PublishVideoRequest,
    validate_utf16_limit,
)
from .http_utils import safe_json_error_summary

TIKTOK_BASE_URL = "https://open.tiktokapis.com/v2"
# En dessous de 64 Mo, TikTok accepte un envoi en un seul bloc (chunk)
SINGLE_CHUNK_MAX_BYTES = 64 * 1024 * 1024
DEFAULT_CHUNK_BYTES = 10 * 1024 * 1024


def compute_video_chunks(video_size: int) -> tuple[int, int]:
    """Calcule `(chunk_size, total_chunk_count)` selon les règles TikTok FILE_UPLOAD."""
    if video_size <= 0:
        raise MediaValidationError("La taille de la vidéo doit être strictement positive.")
    if video_size <= SINGLE_CHUNK_MAX_BYTES:
        return video_size, 1
    # Division entière : le dernier chunk absorbe le reste éventuel (jusqu'à 2× chunk_size)
    total_chunk_count = video_size // DEFAULT_CHUNK_BYTES
    if total_chunk_count > 1000:
        raise MediaValidationError("Vidéo trop volumineuse (max 1000 chunks TikTok).")
    return DEFAULT_CHUNK_BYTES, total_chunk_count


class TikTokPublisherAdapter:
    """Implémente VideoUrlPublisher, VideoFilePublisher et PhotoUrlPublisher."""

    def __init__(self, http_client: httpx.AsyncClient, access_token: str) -> None:
        if not access_token:
            raise ConfigurationError(
                "TIKTOK_ACCESS_TOKEN manquant. Définis-le dans les variables d'environnement."
            )
        self._http = http_client
        self._access_token = access_token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = await self._http.post(
                f"{TIKTOK_BASE_URL}{path}",
                headers=self._headers(),
                json=payload,
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Erreur réseau TikTok {path}: {exc.__class__.__name__}"
            ) from exc

        if resp.status_code >= 400:
            raise ExternalServiceError(
                f"TikTok API {path} a retourné {resp.status_code}: {safe_json_error_summary(resp)}"
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise ExternalServiceError(f"Réponse JSON invalide de TikTok API {path}.") from exc

        err = data.get("error", {}) if isinstance(data, dict) else {}
        if err.get("code", "ok") != "ok":
            raise ExternalServiceError(
                f"TikTok API {path} a échoué: {err.get('code')} - {err.get('message')}"
            )
        return data

    async def _upload_chunks(
        self,
        upload_url: str,
        video_bytes: bytes,
        content_type: str,
        chunk_size: int,
        total_chunk_count: int,
    ) -> None:
        video_size = len(video_bytes)
        for index in range(total_chunk_count):
            start = index * chunk_size
            end_exclusive = video_size if index == total_chunk_count - 1 else start + chunk_size
            chunk = video_bytes[start:end_exclusive]
            headers = {
                "Content-Type": content_type,
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end_exclusive - 1}/{video_size}",
            }
            try:
                resp = await self._http.put(
                    upload_url, headers=headers, content=chunk, timeout=120.0
                )
            except httpx.HTTPError as exc:
                raise ExternalServiceError(
                    f"Erreur réseau chunk {index + 1}/{total_chunk_count}: {exc.__class__.__name__}"
                ) from exc
            if resp.status_code not in (200, 201, 206):
                raise ExternalServiceError(
                    f"Échec upload vidéo TikTok (chunk {index + 1}/{total_chunk_count}): HTTP {resp.status_code}"
                )

    async def publish_video_url(self, request: PublishVideoRequest) -> PublishResponse:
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
        publish_data = (await self._post_json("/post/publish/video/init/", payload)).get("data", {})
        return PublishResponse(
            publish_id=publish_data.get("publish_id"),
            status=publish_data.get("status", "unknown"),
            detail="Vidéo soumise à TikTok (PULL_FROM_URL)",
        )

    async def publish_video_file(
        self,
        video_bytes: bytes,
        content_type: str,
        description: str | None,
        privacy_level: PrivacyLevel,
    ) -> PublishResponse:
        if not video_bytes:
            raise MediaValidationError("Fichier vidéo vide.")
        if len(video_bytes) > MAX_VIDEO_BYTES:
            raise MediaValidationError("Vidéo trop volumineuse (max 200 Mo).")
        if content_type not in ALLOWED_VIDEO_CONTENT_TYPES:
            raise MediaValidationError(
                f"Content-Type vidéo non supporté ({content_type}). Utilise MP4, MOV ou WebM."
            )
        validate_utf16_limit(description, MAX_VIDEO_TITLE_UTF16, "description")

        chunk_size, total_chunk_count = compute_video_chunks(len(video_bytes))
        payload = {
            "post_info": {
                "title": description or "",
                "privacy_level": privacy_level.value,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": len(video_bytes),
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunk_count,
            },
        }
        # Étape 1 : initialise la session FILE_UPLOAD et obtient l'URL signée
        publish_data = (await self._post_json("/post/publish/video/init/", payload)).get("data", {})
        upload_url = publish_data.get("upload_url")
        if not upload_url:
            raise ExternalServiceError("TikTok n'a pas retourné d'upload_url pour FILE_UPLOAD.")

        # Étape 2 : envoie la vidéo par blocs HTTP PUT avec Content-Range
        await self._upload_chunks(
            upload_url=upload_url,
            video_bytes=video_bytes,
            content_type=content_type,
            chunk_size=chunk_size,
            total_chunk_count=total_chunk_count,
        )
        return PublishResponse(
            publish_id=publish_data.get("publish_id"),
            status=publish_data.get("status", "UPLOADED"),
            detail="Vidéo uploadée et soumise à TikTok (FILE_UPLOAD)",
        )

    async def publish_photo_urls(self, request: PublishCarouselRequest) -> PublishResponse:
        # TikTok Photo API n'accepte que PULL_FROM_URL depuis un domaine vérifié
        post_info: dict[str, Any] = {"privacy_level": request.privacy_level.value}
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
        publish_data = (await self._post_json("/post/publish/content/init/", payload)).get("data", {})
        count = len(request.images)
        label = "Image unique" if count == 1 else f"Carrousel ({count} images)"
        return PublishResponse(
            publish_id=publish_data.get("publish_id"),
            status=publish_data.get("status", "unknown"),
            detail=f"{label} soumis à TikTok",
        )


class TikTokOAuthAdapter:
    """Implémente OAuthCodeExchanger pour le Login Kit TikTok."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        client_key: str,
        client_secret: str,
    ) -> None:
        if not client_key or not client_secret:
            raise ConfigurationError(
                "TIKTOK_CLIENT_KEY ou TIKTOK_CLIENT_SECRET manquant côté serveur."
            )
        self._http = http_client
        self._client_key = client_key
        self._client_secret = client_secret

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, object]:
        payload = {
            "client_key": self._client_key,
            "client_secret": self._client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
        try:
            resp = await self._http.post(
                f"{TIKTOK_BASE_URL}/oauth/token/",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data=payload,
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Erreur réseau OAuth TikTok: {exc.__class__.__name__}"
            ) from exc

        if resp.status_code >= 400:
            raise ExternalServiceError(
                f"Échec OAuth TikTok (HTTP {resp.status_code}): {safe_json_error_summary(resp)}"
            )
        data = resp.json()
        if "access_token" not in data:
            raise ExternalServiceError(
                f"Réponse OAuth invalide: {data.get('error', 'missing_access_token')}"
            )
        return data
