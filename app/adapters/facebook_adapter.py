"""Adaptateur Meta Graph API pour les Pages Facebook."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ..core.exceptions import ConfigurationError, ExternalServiceError, MediaValidationError
from ..models import FacebookPageInfo, FacebookPublishResponse
from .http_utils import safe_json_error_summary

GRAPH_BASE = "https://graph.facebook.com"
GRAPH_VIDEO_BASE = "https://graph-video.facebook.com"
PAGE_ID_RE = re.compile(r"^\d{5,30}$")
MAX_FB_PHOTO_BYTES = 10 * 1024 * 1024
MAX_FB_CAROUSEL_PHOTOS = 10


class FacebookPageAdapter:
    """Implémente PageDirectory, SocialTextPublisher, SocialPhotosPublisher et SocialVideoPublisher."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        system_user_token: str,
        default_page_id: str = "",
        graph_version: str = "v22.0",
    ) -> None:
        if not system_user_token:
            raise ConfigurationError(
                "FB_SYSTEM_USER_TOKEN manquant. Définis-le dans les variables d'environnement."
            )
        self._http = http_client
        self._system_user_token = system_user_token
        self._default_page_id = default_page_id
        self._graph_version = graph_version

    def _url(self, path: str, *, video: bool = False) -> str:
        base = GRAPH_VIDEO_BASE if video else GRAPH_BASE
        return f"{base}/{self._graph_version}{path}"

    def _resolve_page_id(self, page_id: str | None) -> str:
        resolved = (page_id or self._default_page_id).strip()
        if not resolved:
            raise ConfigurationError(
                "FB_PAGE_ID manquant. Passe 'page_id' dans la requête ou définis FB_PAGE_ID."
            )
        if not PAGE_ID_RE.match(resolved):
            raise MediaValidationError("Format de 'page_id' invalide (chiffres uniquement).")
        return resolved

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        video: bool = False,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        try:
            resp = await self._http.request(
                method,
                self._url(path, video=video),
                params=params,
                data=data,
                files=files,
                timeout=timeout,
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Erreur réseau Meta Graph API ({path}): {exc.__class__.__name__}"
            ) from exc

        if resp.status_code >= 400:
            raise ExternalServiceError(
                f"Meta Graph API {path} a retourné {resp.status_code}: {safe_json_error_summary(resp)}"
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ExternalServiceError(
                f"Réponse JSON invalide de Meta Graph API ({path})."
            ) from exc
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            raise ExternalServiceError(
                f"Meta Graph API {path} a échoué: {err.get('code')} - {err.get('message')}"
            )
        return payload

    async def _get_page_token(self, page_id: str) -> str:
        data = await self._request(
            "GET",
            "/me/accounts",
            params={"fields": "id,access_token", "access_token": self._system_user_token},
        )
        for page in data.get("data", []):
            if str(page.get("id")) == page_id and page.get("access_token"):
                return str(page["access_token"])
        raise ExternalServiceError(
            f"Page {page_id} introuvable ou non attribuée à ce System User."
        )

    async def list_pages(self) -> list[FacebookPageInfo]:
        data = await self._request(
            "GET",
            "/me/accounts",
            params={"fields": "id,name,tasks", "access_token": self._system_user_token},
        )
        return [
            FacebookPageInfo(
                id=str(p.get("id", "")),
                name=p.get("name"),
                tasks=p.get("tasks", []),
            )
            for p in data.get("data", [])
        ]

    async def publish_text(
        self,
        message: str,
        *,
        link: str | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        data: dict[str, Any] = {"message": message, "access_token": page_token}
        if link:
            data["link"] = link
        res = await self._request("POST", f"/{target_id}/feed", data=data)
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail="Post texte publié sur Facebook",
        )

    async def publish_photos(
        self,
        images: list[tuple[bytes, str, str]],
        *,
        caption: str | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        if not images:
            raise MediaValidationError("Aucune image fournie.")
        if len(images) > MAX_FB_CAROUSEL_PHOTOS:
            raise MediaValidationError(
                f"Maximum {MAX_FB_CAROUSEL_PHOTOS} images par post Facebook."
            )
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)

        if len(images) == 1:
            raw, filename, content_type = images[0]
            data: dict[str, Any] = {"access_token": page_token, "published": "true"}
            if caption:
                data["caption"] = caption
            res = await self._request(
                "POST",
                f"/{target_id}/photos",
                data=data,
                files={"source": (filename, raw, content_type)},
                timeout=60.0,
            )
            return FacebookPublishResponse(
                post_id=res.get("post_id") or res.get("id"),
                page_id=target_id,
                detail="Image publiée sur Facebook",
            )

        attached_media: list[dict[str, str]] = []
        for idx, (raw, filename, content_type) in enumerate(images, start=1):
            res = await self._request(
                "POST",
                f"/{target_id}/photos",
                data={"access_token": page_token, "published": "false"},
                files={"source": (filename or f"photo_{idx}.jpg", raw, content_type)},
                timeout=60.0,
            )
            media_fbid = res.get("id")
            if not media_fbid:
                raise ExternalServiceError(
                    f"Meta n'a pas retourné d'id pour l'image {idx}."
                )
            attached_media.append({"media_fbid": str(media_fbid)})

        feed_data: dict[str, Any] = {
            "access_token": page_token,
            "attached_media": json.dumps(attached_media),
        }
        if caption:
            feed_data["message"] = caption
        res = await self._request("POST", f"/{target_id}/feed", data=feed_data)
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail=f"Carrousel ({len(images)} images) publié sur Facebook",
        )

    async def publish_video(
        self,
        video_bytes: bytes,
        filename: str,
        content_type: str,
        *,
        title: str | None = None,
        description: str | None = None,
        thumbnail: tuple[bytes, str, str] | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        if not video_bytes:
            raise MediaValidationError("Fichier vidéo vide.")
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        data: dict[str, Any] = {"access_token": page_token}
        if title:
            data["title"] = title
        if description:
            data["description"] = description
        files: dict[str, Any] = {"source": (filename, video_bytes, content_type)}
        if thumbnail is not None:
            thumb_bytes, thumb_name, thumb_mime = thumbnail
            files["thumb"] = (thumb_name, thumb_bytes, thumb_mime)
        res = await self._request(
            "POST",
            f"/{target_id}/videos",
            data=data,
            files=files,
            video=True,
            timeout=180.0,
        )
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail="Vidéo publiée sur Facebook" + (" avec miniature" if thumbnail else ""),
        )
