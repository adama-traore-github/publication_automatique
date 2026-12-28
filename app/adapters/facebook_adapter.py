"""Adaptateur Meta Graph API pour les Pages Facebook."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any

import httpx

from ..core.exceptions import ConfigurationError, ExternalServiceError, MediaValidationError
from ..core.limits import MAX_FB_CAROUSEL_PHOTOS, MAX_FB_PHOTO_BYTES
from ..models import (
    FacebookInsightPoint,
    FacebookPageInfo,
    FacebookPageInsightsResponse,
    FacebookPublishResponse,
    FacebookReelInsightsResponse,
    FacebookReelSummary,
    FacebookTokenCheckResponse,
    validate_fb_schedule_time,
)
from .http_utils import safe_json_error_summary

GRAPH_BASE = "https://graph.facebook.com"
GRAPH_VIDEO_BASE = "https://graph-video.facebook.com"
PAGE_ID_RE = re.compile(r"^\d{5,30}$")
POST_ID_RE = re.compile(r"^\d{5,30}(_\d{5,30})?$")
VIDEO_ID_RE = re.compile(r"^\d{5,30}$")
# Métriques actuelles Meta Graph API v22+ (page_impressions/page_fans sont dépréciées)
PAGE_INSIGHT_METRICS = (
    "page_media_view",
    "page_total_media_view_unique",
    "page_follows",
    "page_daily_follows_unique",
    "page_views_total",
    "page_post_engagements",
)


DEFAULT_PAGE_TOKEN_TTL_SECONDS = 900


class PageTokenCache:
    """Cache mémoire TTL des page_access_token indexé par empreinte SHA-256."""

    def __init__(self, ttl_seconds: int = DEFAULT_PAGE_TOKEN_TTL_SECONDS) -> None:
        self._ttl_seconds = max(30, ttl_seconds)
        self._lock = asyncio.Lock()
        self._entries: dict[tuple[str, str], tuple[str, float]] = {}

    @staticmethod
    def _key(system_user_token: str, page_id: str) -> tuple[str, str]:
        # Ne conserve jamais le System User Token brut comme clé de cache
        digest = hashlib.sha256(system_user_token.encode("utf-8")).hexdigest()
        return (digest, page_id)

    async def get(self, system_user_token: str, page_id: str) -> str | None:
        key = self._key(system_user_token, page_id)
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            token, expires_at = entry
            if time.monotonic() >= expires_at:
                self._entries.pop(key, None)
                return None
            return token

    async def set(self, system_user_token: str, page_id: str, page_token: str) -> None:
        key = self._key(system_user_token, page_id)
        async with self._lock:
            self._entries[key] = (page_token, time.monotonic() + self._ttl_seconds)

    async def invalidate(self, system_user_token: str, page_id: str) -> None:
        key = self._key(system_user_token, page_id)
        async with self._lock:
            self._entries.pop(key, None)


class FacebookPageAdapter:
    """Implémente les contrats Pages, publication, édition et insights Meta Graph API."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        system_user_token: str,
        default_page_id: str = "",
        graph_version: str = "v22.0",
        page_aliases: dict[str, str] | None = None,
        token_cache: PageTokenCache | None = None,
    ) -> None:
        if not system_user_token:
            raise ConfigurationError(
                "FB_SYSTEM_USER_TOKEN manquant. Définis-le dans les variables d'environnement."
            )
        self._http = http_client
        self._system_user_token = system_user_token
        self._default_page_id = default_page_id
        self._graph_version = graph_version
        self._page_aliases = {k.lower(): v for k, v in (page_aliases or {}).items()}
        self._token_cache = token_cache

    def _url(self, path: str, *, video: bool = False) -> str:
        base = GRAPH_VIDEO_BASE if video else GRAPH_BASE
        return f"{base}/{self._graph_version}{path}"

    def _resolve_page_id(self, page_id: str | None) -> str:
        raw = (page_id or self._default_page_id).strip()
        if not raw:
            raise ConfigurationError(
                "FB_PAGE_ID manquant. Passe 'page_id' (ID ou alias) ou définis FB_PAGE_ID."
            )
        if PAGE_ID_RE.match(raw):
            return raw
        aliased = self._page_aliases.get(raw.lower())
        if aliased and PAGE_ID_RE.match(aliased):
            return aliased
        raise MediaValidationError(
            "Format ou alias 'page_id' invalide (chiffres uniquement ou alias présent dans FB_PAGE_ALIASES)."
        )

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
        cache_page_id: str | None = None,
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
            summary = safe_json_error_summary(resp)
            # Invalide le page_token en cache en cas d'erreur d'authentification Meta
            if (
                self._token_cache is not None
                and cache_page_id
                and (resp.status_code == 401 or "190" in summary)
            ):
                await self._token_cache.invalidate(self._system_user_token, cache_page_id)
            raise ExternalServiceError(
                f"Meta Graph API {path} a retourné {resp.status_code}: {summary}"
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ExternalServiceError(
                f"Réponse JSON invalide de Meta Graph API ({path})."
            ) from exc
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            err_code = err.get("code")
            if self._token_cache is not None and cache_page_id and err_code == 190:
                await self._token_cache.invalidate(self._system_user_token, cache_page_id)
            raise ExternalServiceError(
                f"Meta Graph API {path} a échoué: {err_code} - {err.get('message')}"
            )
        return payload

    async def _get_page_token(self, page_id: str) -> str:
        # Réutilise le token de Page tant qu'il est en cache (réduit les appels /me/accounts)
        if self._token_cache is not None:
            cached = await self._token_cache.get(self._system_user_token, page_id)
            if cached is not None:
                return cached

        # Meta interdit de publier directement avec le System User Token :
        # on récupère d'abord la clé propre à la Page ciblée via GET /me/accounts.
        data = await self._request(
            "GET",
            "/me/accounts",
            params={"fields": "id,access_token", "access_token": self._system_user_token},
        )
        for page in data.get("data", []):
            pid = str(page.get("id"))
            tok = page.get("access_token")
            if pid and tok and self._token_cache is not None:
                await self._token_cache.set(self._system_user_token, pid, str(tok))
            if pid == page_id and tok:
                return str(tok)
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

    async def check_token(self) -> FacebookTokenCheckResponse:
        """Vérifie en direct les permissions accordées au token et les Pages accessibles."""
        perms_data = await self._request(
            "GET",
            "/me/permissions",
            params={"access_token": self._system_user_token},
        )
        granted = sorted(
            str(p["permission"])
            for p in perms_data.get("data", [])
            if isinstance(p, dict) and p.get("status") == "granted" and p.get("permission")
        )
        pages = await self.list_pages()
        return FacebookTokenCheckResponse(
            valid=True,
            granted_permissions=granted,
            read_insights_granted="read_insights" in granted,
            pages=pages,
        )

    def _apply_schedule(self, data: dict[str, Any], scheduled_publish_time: int | None) -> bool:
        """Applique la programmation Meta (`published=false` + timestamp) si demandée."""
        if scheduled_publish_time is None:
            return False
        try:
            ts = validate_fb_schedule_time(scheduled_publish_time)
        except ValueError as exc:
            raise MediaValidationError(str(exc)) from exc
        data["published"] = "false"
        data["scheduled_publish_time"] = str(ts)
        return True

    async def _rupload_start_and_transfer(
        self,
        edge: str,
        target_id: str,
        page_token: str,
        video_bytes: bytes,
    ) -> str:
        """Phases 1 & 2 (start + rupload binaire) communes aux Video Stories et Reels."""
        if not video_bytes:
            raise MediaValidationError("Fichier vidéo vide.")
        # Phase 1 : ouvre une session d'upload et récupère video_id + upload_url dédiée
        start_res = await self._request(
            "POST",
            f"/{target_id}/{edge}",
            data={"upload_phase": "start", "access_token": page_token},
        )
        video_id = start_res.get("video_id")
        upload_url = start_res.get("upload_url")
        if not video_id or not upload_url:
            raise ExternalServiceError(
                f"Meta n'a pas retourné video_id/upload_url pour /{edge}."
            )
        # Phase 2 : envoie les octets bruts sur rupload.facebook.com (auth OAuth obligatoire)
        headers = {
            "Authorization": f"OAuth {page_token}",
            "offset": "0",
            "file_size": str(len(video_bytes)),
        }
        try:
            resp = await self._http.post(
                upload_url,
                headers=headers,
                content=video_bytes,
                timeout=180.0,
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Erreur réseau pendant l'upload /{edge}: {exc.__class__.__name__}"
            ) from exc
        if resp.status_code >= 400:
            raise ExternalServiceError(
                f"Échec upload binaire /{edge}: HTTP {resp.status_code} ({safe_json_error_summary(resp)})"
            )
        return str(video_id)

    async def publish_text(
        self,
        message: str,
        *,
        link: str | None = None,
        scheduled_publish_time: int | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        data: dict[str, Any] = {"message": message, "access_token": page_token}
        if link:
            data["link"] = link
        scheduled = self._apply_schedule(data, scheduled_publish_time)
        res = await self._request("POST", f"/{target_id}/feed", data=data)
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail="Post texte programmé sur Facebook" if scheduled else "Post texte publié sur Facebook",
        )

    async def publish_photos(
        self,
        images: list[tuple[bytes, str, str]],
        *,
        caption: str | None = None,
        scheduled_publish_time: int | None = None,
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
            scheduled = self._apply_schedule(data, scheduled_publish_time)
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
                detail="Image programmée sur Facebook" if scheduled else "Image publiée sur Facebook",
            )

        # Carrousel (N + 1 appels) : on upload d'abord chaque photo en invisible
        # (published=false) pour éviter N posts séparés, puis on regroupe les IDs sur /feed.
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
        scheduled = self._apply_schedule(feed_data, scheduled_publish_time)
        res = await self._request("POST", f"/{target_id}/feed", data=feed_data)
        action = "programmé" if scheduled else "publié"
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail=f"Carrousel ({len(images)} images) {action} sur Facebook",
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
        scheduled_publish_time: int | None = None,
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
        scheduled = self._apply_schedule(data, scheduled_publish_time)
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
        action = "programmée" if scheduled else "publiée"
        return FacebookPublishResponse(
            post_id=res.get("id"),
            page_id=target_id,
            detail=f"Vidéo {action} sur Facebook" + (" avec miniature" if thumbnail else ""),
        )

    async def publish_photo_story(
        self,
        image_bytes: bytes,
        filename: str,
        content_type: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        if not image_bytes:
            raise MediaValidationError("Fichier image vide.")
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        upload_res = await self._request(
            "POST",
            f"/{target_id}/photos",
            data={"access_token": page_token, "published": "false"},
            files={"source": (filename, image_bytes, content_type)},
            timeout=60.0,
        )
        photo_id = upload_res.get("id")
        if not photo_id:
            raise ExternalServiceError("Meta n'a pas retourné d'id pour la photo story.")
        story_res = await self._request(
            "POST",
            f"/{target_id}/photo_stories",
            data={"photo_id": str(photo_id), "access_token": page_token},
        )
        return FacebookPublishResponse(
            post_id=story_res.get("post_id") or story_res.get("id") or str(photo_id),
            page_id=target_id,
            detail="Photo Story publiée sur Facebook",
        )

    async def publish_video_story(
        self,
        video_bytes: bytes,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        video_id = await self._rupload_start_and_transfer(
            "video_stories", target_id, page_token, video_bytes
        )
        finish_res = await self._request(
            "POST",
            f"/{target_id}/video_stories",
            data={
                "upload_phase": "finish",
                "video_id": video_id,
                "access_token": page_token,
            },
        )
        return FacebookPublishResponse(
            post_id=finish_res.get("post_id") or finish_res.get("id") or video_id,
            page_id=target_id,
            detail="Video Story publiée sur Facebook",
        )

    async def _upload_reel_thumbnail(
        self,
        video_id: str,
        page_token: str,
        thumbnail: tuple[bytes, str, str],
    ) -> None:
        """Définit la miniature préférée d'un Reel via POST /{video_id}/thumbnails."""
        thumb_bytes, thumb_name, thumb_mime = thumbnail
        await self._request(
            "POST",
            f"/{video_id}/thumbnails",
            data={"access_token": page_token, "is_preferred": "true"},
            files={"source": (thumb_name, thumb_bytes, thumb_mime)},
            timeout=60.0,
        )

    async def publish_reel(
        self,
        video_bytes: bytes,
        *,
        description: str | None = None,
        thumbnail: tuple[bytes, str, str] | None = None,
        draft: bool = False,
        scheduled_publish_time: int | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        if draft and scheduled_publish_time is not None:
            raise MediaValidationError(
                "Impossible de combiner 'draft=true' et 'scheduled_publish_time'."
            )
        if thumbnail is not None:
            thumb_bytes, _, thumb_mime = thumbnail
            if not thumb_bytes:
                raise MediaValidationError("Fichier miniature vide.")
            if len(thumb_bytes) > MAX_FB_PHOTO_BYTES:
                raise MediaValidationError(
                    f"La miniature dépasse la limite de {MAX_FB_PHOTO_BYTES // (1024 * 1024)} Mo."
                )
            if thumb_mime not in ("image/jpeg", "image/png"):
                raise MediaValidationError(
                    "Miniature Facebook : format JPEG ou PNG requis."
                )
        ts: int | None = None
        if scheduled_publish_time is not None:
            try:
                ts = validate_fb_schedule_time(scheduled_publish_time)
            except ValueError as exc:
                raise MediaValidationError(str(exc)) from exc

        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        video_id = await self._rupload_start_and_transfer(
            "video_reels", target_id, page_token, video_bytes
        )
        finish_data: dict[str, Any] = {
            "upload_phase": "finish",
            "video_id": video_id,
            "access_token": page_token,
        }
        if description:
            finish_data["description"] = description
        if draft:
            finish_data["video_state"] = "DRAFT"
            detail = "Reel enregistré en brouillon sur Facebook"
        elif ts is not None:
            finish_data["video_state"] = "SCHEDULED"
            finish_data["scheduled_publish_time"] = str(ts)
            detail = "Reel programmé sur Facebook"
        else:
            finish_data["video_state"] = "PUBLISHED"
            detail = "Reel publié sur Facebook"

        finish_res = await self._request(
            "POST", f"/{target_id}/video_reels", data=finish_data
        )
        post_id = finish_res.get("post_id") or finish_res.get("id") or video_id

        # Meta refuse la miniature dans /video_reels : il faut obligatoirement
        # l'envoyer après la phase finish via POST /{video_id}/thumbnails.
        if thumbnail is not None:
            try:
                await self._upload_reel_thumbnail(video_id, page_token, thumbnail)
            except ExternalServiceError as exc:
                # Remonte video_id/post_id pour éviter une double publication au retry
                raise ExternalServiceError(
                    f"Reel créé (video_id={video_id}, post_id={post_id}) mais échec de l'envoi de la miniature : {exc}"
                ) from exc
            detail += " avec miniature"

        return FacebookPublishResponse(
            post_id=post_id,
            page_id=target_id,
            detail=detail,
        )

    def _validate_post_and_page(self, post_id: str, page_id: str | None) -> tuple[str, str]:
        """Valide le format de post_id et déduit la Page si post_id est au format page_id_item_id."""
        cleaned = post_id.strip()
        if not POST_ID_RE.match(cleaned):
            raise MediaValidationError(
                "Format 'post_id' invalide (chiffres uniquement ou format page_id_post_id)."
            )
        if "_" in cleaned:
            prefix_page_id = cleaned.split("_", 1)[0]
            if page_id is not None:
                resolved = self._resolve_page_id(page_id)
                if resolved != prefix_page_id:
                    raise MediaValidationError(
                        "Le 'page_id' fourni ne correspond pas au préfixe du 'post_id'."
                    )
                return cleaned, resolved
            return cleaned, prefix_page_id
        return cleaned, self._resolve_page_id(page_id)

    async def update_post_message(
        self,
        post_id: str,
        message: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        """Met à jour le texte d'un post Facebook existant via POST /{post_id}."""
        if not message or not message.strip():
            raise MediaValidationError("Le message ne peut pas être vide.")
        cleaned_post_id, target_id = self._validate_post_and_page(post_id, page_id)
        page_token = await self._get_page_token(target_id)
        res = await self._request(
            "POST",
            f"/{cleaned_post_id}",
            data={"message": message, "access_token": page_token},
        )
        if res.get("success") is False:
            raise ExternalServiceError(
                f"Meta a refusé la modification du post {cleaned_post_id}."
            )
        return FacebookPublishResponse(
            post_id=cleaned_post_id,
            page_id=target_id,
            detail="Texte du post mis à jour sur Facebook",
        )

    async def delete_post(
        self,
        post_id: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse:
        """Supprime un post Facebook existant via DELETE /{post_id}."""
        cleaned_post_id, target_id = self._validate_post_and_page(post_id, page_id)
        page_token = await self._get_page_token(target_id)
        res = await self._request(
            "DELETE",
            f"/{cleaned_post_id}",
            params={"access_token": page_token},
        )
        if res.get("success") is False:
            raise ExternalServiceError(
                f"Meta a refusé la suppression du post {cleaned_post_id}."
            )
        return FacebookPublishResponse(
            post_id=cleaned_post_id,
            page_id=target_id,
            detail="Post supprimé sur Facebook",
        )

    @staticmethod
    def _parse_insights_entries(raw: dict[str, Any]) -> dict[str, list[FacebookInsightPoint]]:
        entries = raw.get("data")
        parsed: dict[str, list[FacebookInsightPoint]] = {}
        if not isinstance(entries, list):
            return parsed
        for metric_item in entries:
            if not isinstance(metric_item, dict):
                continue
            name = metric_item.get("name")
            values = metric_item.get("values")
            if not isinstance(name, str) or not isinstance(values, list):
                continue
            parsed[name] = [
                FacebookInsightPoint(
                    end_time=str(pt.get("end_time", "")),
                    value=pt.get("value"),
                )
                for pt in values
                if isinstance(pt, dict) and pt.get("end_time") is not None
            ]
        return parsed

    async def get_page_insights(
        self,
        *,
        days: int = 14,
        page_id: str | None = None,
    ) -> FacebookPageInsightsResponse:
        """Récupère les compteurs de base et courbes quotidiennes (requiert `read_insights`)."""
        if not 1 <= days <= 90:
            raise MediaValidationError("Le paramètre 'days' doit être compris entre 1 et 90.")
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)

        basic = await self._request(
            "GET",
            f"/{target_id}",
            params={
                "fields": "id,name,followers_count,fan_count,talking_about_count",
                "access_token": page_token,
            },
            cache_page_id=target_id,
        )
        until = int(time.time())
        since = until - days * 86400
        insights: dict[str, list[FacebookInsightPoint]] = {}
        unavailable: list[str] = []

        try:
            raw_insights = await self._request(
                "GET",
                f"/{target_id}/insights",
                params={
                    "metric": ",".join(PAGE_INSIGHT_METRICS),
                    "period": "day",
                    "since": str(since),
                    "until": str(until),
                    "access_token": page_token,
                },
                cache_page_id=target_id,
            )
            insights = self._parse_insights_entries(raw_insights)
        except ExternalServiceError as exc:
            # Si une seule métrique est dépréciée (code 100), Meta rejette tout le lot :
            # on retente métrique par métrique pour ne pas perdre le reste des courbes.
            if "100" not in str(exc):
                raise
            for metric in PAGE_INSIGHT_METRICS:
                try:
                    raw_single = await self._request(
                        "GET",
                        f"/{target_id}/insights",
                        params={
                            "metric": metric,
                            "period": "day",
                            "since": str(since),
                            "until": str(until),
                            "access_token": page_token,
                        },
                        cache_page_id=target_id,
                    )
                    insights.update(self._parse_insights_entries(raw_single))
                except ExternalServiceError as single_exc:
                    if "100" in str(single_exc):
                        unavailable.append(metric)
                    else:
                        raise

        return FacebookPageInsightsResponse(
            page_id=target_id,
            name=basic.get("name"),
            followers_count=basic.get("followers_count"),
            fan_count=basic.get("fan_count"),
            talking_about_count=basic.get("talking_about_count"),
            days=days,
            read_insights_available=bool(insights),
            unavailable_metrics=unavailable,
            insights=insights,
        )

    async def get_reel_insights(
        self,
        video_id: str,
        *,
        page_id: str | None = None,
    ) -> FacebookReelInsightsResponse:
        """Récupère les métriques détaillées d'un Reel via `/{video_id}/video_insights`."""
        cleaned = video_id.strip()
        if not VIDEO_ID_RE.match(cleaned):
            raise MediaValidationError(
                "Format 'video_id' invalide (5 à 30 chiffres attendus)."
            )
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        raw = await self._request(
            "GET",
            f"/{cleaned}/video_insights",
            params={"access_token": page_token},
            cache_page_id=target_id,
        )
        metrics: dict[str, Any] = {}
        entries = raw.get("data")
        if isinstance(entries, list):
            for item in entries:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                values = item.get("values")
                if isinstance(name, str) and isinstance(values, list) and values:
                    first = values[0]
                    if isinstance(first, dict) and "value" in first:
                        metrics[name] = first["value"]
        return FacebookReelInsightsResponse(
            video_id=cleaned,
            page_id=target_id,
            metrics=metrics,
        )

    async def list_reels(
        self,
        *,
        limit: int = 20,
        page_id: str | None = None,
    ) -> list[FacebookReelSummary]:
        """Liste les derniers Reels publiés sur une Page (IDs, vues, date, durée)."""
        if not 1 <= limit <= 100:
            raise MediaValidationError("Le paramètre 'limit' doit être compris entre 1 et 100.")
        target_id = self._resolve_page_id(page_id)
        page_token = await self._get_page_token(target_id)
        raw = await self._request(
            "GET",
            f"/{target_id}/video_reels",
            params={
                "fields": "id,created_time,description,views,length",
                "limit": str(limit),
                "access_token": page_token,
            },
            cache_page_id=target_id,
        )
        reels: list[FacebookReelSummary] = []
        for item in raw.get("data", []):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            reels.append(
                FacebookReelSummary(
                    id=str(item["id"]),
                    created_time=item.get("created_time"),
                    description=item.get("description"),
                    views=item.get("views"),
                    length=item.get("length"),
                )
            )
        return reels
