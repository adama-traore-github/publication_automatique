"""Interfaces fines (ISP) pour la publication et le stockage de médias.

Chaque adaptateur n'implémente que les contrats réellement supportés par
sa plateforme (évite les méthodes factices et respecte LSP).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from ..models import (
    FacebookPageInfo,
    FacebookPageInsightsResponse,
    FacebookPublishResponse,
    FacebookReelInsightsResponse,
    FacebookReelSummary,
    FacebookTokenCheckResponse,
    PrivacyLevel,
    PublishCarouselRequest,
    PublishResponse,
    PublishVideoRequest,
)


# --- Contrats TikTok (Content Posting API & OAuth v2) ---
@runtime_checkable
class VideoUrlPublisher(Protocol):
    async def publish_video_url(self, request: PublishVideoRequest) -> PublishResponse: ...


@runtime_checkable
class VideoFilePublisher(Protocol):
    async def publish_video_file(
        self,
        video_bytes: bytes,
        content_type: str,
        description: str | None,
        privacy_level: PrivacyLevel,
    ) -> PublishResponse: ...


@runtime_checkable
class PhotoUrlPublisher(Protocol):
    async def publish_photo_urls(self, request: PublishCarouselRequest) -> PublishResponse: ...


@runtime_checkable
class OAuthCodeExchanger(Protocol):
    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, object]: ...


# --- Contrats Facebook Pages (Meta Graph API) ---
@runtime_checkable
class PageDirectory(Protocol):
    async def list_pages(self) -> list[FacebookPageInfo]: ...
    async def check_token(self) -> FacebookTokenCheckResponse: ...


@runtime_checkable
class SocialTextPublisher(Protocol):
    async def publish_text(
        self,
        message: str,
        *,
        link: str | None = None,
        scheduled_publish_time: int | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialPhotosPublisher(Protocol):
    async def publish_photos(
        self,
        images: list[tuple[bytes, str, str]],
        *,
        caption: str | None = None,
        scheduled_publish_time: int | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialVideoPublisher(Protocol):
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
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialStoryPublisher(Protocol):
    async def publish_photo_story(
        self,
        image_bytes: bytes,
        filename: str,
        content_type: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...

    async def publish_video_story(
        self,
        video_bytes: bytes,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialReelPublisher(Protocol):
    async def publish_reel(
        self,
        video_bytes: bytes,
        *,
        description: str | None = None,
        thumbnail: tuple[bytes, str, str] | None = None,
        draft: bool = False,
        scheduled_publish_time: int | None = None,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialPostManager(Protocol):
    async def update_post_message(
        self,
        post_id: str,
        message: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...

    async def delete_post(
        self,
        post_id: str,
        *,
        page_id: str | None = None,
    ) -> FacebookPublishResponse: ...


@runtime_checkable
class SocialInsightsReader(Protocol):
    async def get_page_insights(
        self,
        *,
        days: int = 14,
        page_id: str | None = None,
    ) -> FacebookPageInsightsResponse: ...

    async def get_reel_insights(
        self,
        video_id: str,
        *,
        page_id: str | None = None,
    ) -> FacebookReelInsightsResponse: ...

    async def list_reels(
        self,
        *,
        limit: int = 20,
        page_id: str | None = None,
    ) -> list[FacebookReelSummary]: ...


# --- Contrat de stockage temporaire des médias locaux ---
@runtime_checkable
class ImageStorage(Protocol):
    def validate(self, data: bytes, max_bytes: int) -> tuple[str, str]: ...
    def store_for_public_fetch(self, data: bytes) -> tuple[str, str]: ...
    def resolve(self, filename: str) -> Path | None: ...
