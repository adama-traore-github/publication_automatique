"""Client Meta Graph API pour la publication sur des Pages Facebook.

Supporte un System User token (recommandé : sans expiration) pour résoudre
dynamiquement le `page_access_token` via `/me/accounts`, sans stocker ni
exposer les tokens de page dans les réponses API ou les logs.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

DEFAULT_GRAPH_VERSION = "v22.0"
GRAPH_BASE = "https://graph.facebook.com"
GRAPH_VIDEO_BASE = "https://graph-video.facebook.com"
PAGE_ID_RE = re.compile(r"^\d{5,30}$")
GRAPH_VERSION_RE = re.compile(r"^v\d+\.\d+$")
MAX_FB_PHOTO_BYTES = 10 * 1024 * 1024  # 10 Mo
MAX_FB_CAROUSEL_PHOTOS = 10


class FacebookApiError(Exception):
    """Erreur levée lors d'un appel à l'API Meta Graph (sans fuite de secrets)."""


def _get_graph_version() -> str:
    raw = os.getenv("FB_GRAPH_VERSION", DEFAULT_GRAPH_VERSION).strip()
    if not GRAPH_VERSION_RE.match(raw):
        return DEFAULT_GRAPH_VERSION
    return raw


def _validate_page_id(page_id: str | None) -> str:
    resolved = (page_id or os.getenv("FB_PAGE_ID", "")).strip()
    if not resolved:
        raise FacebookApiError(
            "FB_PAGE_ID manquant. Passe 'page_id' dans la requête ou définis FB_PAGE_ID."
        )
    if not PAGE_ID_RE.match(resolved):
        raise FacebookApiError("Format de 'page_id' invalide (chiffres uniquement).")
    return resolved


def _safe_meta_error(resp: httpx.Response) -> str:
    """Extrait code/message Meta sans exposer le payload ni les tokens."""
    try:
        body = resp.json()
    except ValueError:
        return "réponse non-JSON"
    err = body.get("error", {}) if isinstance(body, dict) else {}
    code = err.get("code", "unknown")
    message = err.get("message", "")
    return f"{code} - {message}" if message else str(code)


class FacebookClient:
    """Client Meta Graph API pour publier sur des Pages Facebook."""

    def __init__(
        self,
        system_user_token: str | None = None,
        default_page_id: str | None = None,
        graph_version: str | None = None,
    ) -> None:
        token = (system_user_token or os.getenv("FB_SYSTEM_USER_TOKEN", "")).strip()
        if not token:
            raise FacebookApiError(
                "FB_SYSTEM_USER_TOKEN manquant. Définis-le dans les variables d'environnement."
            )
        self.system_user_token = token
        self.default_page_id = (default_page_id or os.getenv("FB_PAGE_ID", "")).strip()
        self.graph_version = (
            graph_version
            if graph_version and GRAPH_VERSION_RE.match(graph_version)
            else _get_graph_version()
        )

    def _url(self, path: str, *, video: bool = False) -> str:
        base = GRAPH_VIDEO_BASE if video else GRAPH_BASE
        return f"{base}/{self.graph_version}{path}"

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
        url = self._url(path, video=video)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    files=files,
                )
        except httpx.HTTPError as exc:
            raise FacebookApiError(
                f"Erreur réseau Meta Graph API ({path}): {exc.__class__.__name__}"
            ) from exc

        if resp.status_code >= 400:
            raise FacebookApiError(
                f"Meta Graph API {path} a retourné {resp.status_code}: {_safe_meta_error(resp)}"
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise FacebookApiError(
                f"Réponse JSON invalide de Meta Graph API ({path})."
            ) from exc
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            raise FacebookApiError(
                f"Meta Graph API {path} a échoué: {err.get('code')} - {err.get('message')}"
            )
        return payload

    async def list_pages(self) -> list[dict[str, Any]]:
        """Liste les Pages accessibles sans jamais retourner leurs tokens."""
        data = await self._request(
            "GET",
            "/me/accounts",
            params={
                "fields": "id,name,tasks",
                "access_token": self.system_user_token,
            },
        )
        raw_pages = data.get("data", [])
        return [
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "tasks": p.get("tasks", []),
            }
            for p in raw_pages
        ]

    async def _get_page_token(self, page_id: str) -> str:
        """Résout le token de la Page demandée via le System User token."""
        data = await self._request(
            "GET",
            "/me/accounts",
            params={
                "fields": "id,access_token",
                "access_token": self.system_user_token,
            },
        )
        for page in data.get("data", []):
            if str(page.get("id")) == page_id and page.get("access_token"):
                return str(page["access_token"])
        raise FacebookApiError(
            f"Page {page_id} introuvable ou non attribuée à ce System User."
        )

    async def publish_text(
        self,
        message: str,
        *,
        link: str | None = None,
        page_id: str | None = None,
    ) -> dict[str, Any]:
        """Publie un post texte (avec lien optionnel) sur la Page."""
        target_id = _validate_page_id(page_id or self.default_page_id)
        page_token = await self._get_page_token(target_id)
        data: dict[str, Any] = {"message": message, "access_token": page_token}
        if link:
            data["link"] = link
        res = await self._request("POST", f"/{target_id}/feed", data=data)
        return {
            "post_id": res.get("id"),
            "page_id": target_id,
            "detail": "Post texte publié sur Facebook",
        }

    async def publish_photos(
        self,
        images: list[tuple[bytes, str, str]],
        *,
        caption: str | None = None,
        page_id: str | None = None,
    ) -> dict[str, Any]:
        """Publie 1 image ou un carrousel (2 à 10 images) sur la Page.

        Chaque élément de `images` est `(bytes, filename, content_type)`.
        """
        if not images:
            raise FacebookApiError("Aucune image fournie.")
        if len(images) > MAX_FB_CAROUSEL_PHOTOS:
            raise FacebookApiError(
                f"Maximum {MAX_FB_CAROUSEL_PHOTOS} images par post Facebook."
            )
        target_id = _validate_page_id(page_id or self.default_page_id)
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
            return {
                "post_id": res.get("post_id") or res.get("id"),
                "page_id": target_id,
                "detail": "Image publiée sur Facebook",
            }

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
                raise FacebookApiError(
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
        return {
            "post_id": res.get("id"),
            "page_id": target_id,
            "detail": f"Carrousel ({len(images)} images) publié sur Facebook",
        }

    async def publish_video(
        self,
        video_bytes: bytes,
        filename: str,
        content_type: str,
        *,
        title: str | None = None,
        description: str | None = None,
        page_id: str | None = None,
    ) -> dict[str, Any]:
        """Publie une vidéo locale sur la Page via `graph-video.facebook.com`."""
        if not video_bytes:
            raise FacebookApiError("Fichier vidéo vide.")
        target_id = _validate_page_id(page_id or self.default_page_id)
        page_token = await self._get_page_token(target_id)
        data: dict[str, Any] = {"access_token": page_token}
        if title:
            data["title"] = title
        if description:
            data["description"] = description
        res = await self._request(
            "POST",
            f"/{target_id}/videos",
            data=data,
            files={"source": (filename, video_bytes, content_type)},
            video=True,
            timeout=180.0,
        )
        return {
            "post_id": res.get("id"),
            "page_id": target_id,
            "detail": "Vidéo publiée sur Facebook",
        }


def get_facebook_client() -> FacebookClient:
    """Renvoie une instance du client Meta Graph API."""
    return FacebookClient()
