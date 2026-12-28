"""Câblage d'injection de dépendances FastAPI (DIP)."""

from __future__ import annotations

import httpx
from fastapi import Depends, HTTPException, Request

from .adapters.facebook_adapter import FacebookPageAdapter, PageTokenCache
from .adapters.media_store import LocalImageStore
from .adapters.tiktok_adapter import TikTokOAuthAdapter, TikTokPublisherAdapter
from .core.config import Settings
from .core.exceptions import ConfigurationError
from .core.security import get_settings
from .ports.publisher import ImageStorage, OAuthCodeExchanger
from .services.jobs import PublishJobStore
from .services.publishing import TikTokPublishingService


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Fournit le client HTTP mutualisé géré par le lifespan FastAPI."""
    return request.app.state.http_client


def get_job_store(request: Request) -> PublishJobStore:
    """Fournit le gestionnaire de jobs asynchrones géré par le lifespan FastAPI."""
    return request.app.state.job_store


def get_image_storage(settings: Settings = Depends(get_settings)) -> ImageStorage:
    """Instancie le stockage temporaire local pour les images TikTok (PULL_FROM_URL)."""
    return LocalImageStore(
        media_dir=settings.media_dir,
        public_base_url=settings.public_base_url,
        ttl_seconds=settings.media_ttl_seconds,
    )


def get_tiktok_adapter(
    http_client: httpx.AsyncClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
) -> TikTokPublisherAdapter:
    """Fournit l'adaptateur TikTok ; renvoie HTTP 503 si le token est absent."""
    try:
        return TikTokPublisherAdapter(
            http_client=http_client,
            access_token=settings.tiktok_access_token,
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def get_tiktok_service(
    adapter: TikTokPublisherAdapter = Depends(get_tiktok_adapter),
    image_storage: ImageStorage = Depends(get_image_storage),
) -> TikTokPublishingService:
    return TikTokPublishingService(
        video_url_publisher=adapter,
        video_file_publisher=adapter,
        photo_url_publisher=adapter,
        image_storage=image_storage,
    )


def get_tiktok_oauth(
    http_client: httpx.AsyncClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
) -> OAuthCodeExchanger:
    try:
        return TikTokOAuthAdapter(
            http_client=http_client,
            client_key=settings.tiktok_client_key,
            client_secret=settings.tiktok_client_secret,
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def get_fb_token_cache(request: Request) -> PageTokenCache | None:
    """Fournit le cache TTL des tokens de Page géré par le lifespan FastAPI."""
    return getattr(request.app.state, "fb_token_cache", None)


def get_facebook_adapter(
    http_client: httpx.AsyncClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
    token_cache: PageTokenCache | None = Depends(get_fb_token_cache),
) -> FacebookPageAdapter:
    """Fournit l'adaptateur Meta Graph API ; renvoie HTTP 503 si le token est absent."""
    try:
        return FacebookPageAdapter(
            http_client=http_client,
            system_user_token=settings.fb_system_user_token,
            default_page_id=settings.fb_page_id,
            graph_version=settings.fb_graph_version,
            page_aliases=settings.fb_page_aliases,
            token_cache=token_cache,
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
