"""Service d'orchestration indépendant des SDK externes (SRP, OCP, DIP)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from ..core.exceptions import MediaValidationError
from ..models import (
    MAX_PHOTO_DESCRIPTION_UTF16,
    MAX_PHOTO_TITLE_UTF16,
    MAX_PHOTOS_PER_POST,
    PrivacyLevel,
    PublishCarouselRequest,
    PublishResponse,
    PublishVideoRequest,
    WebhookPayload,
    validate_utf16_limit,
)
from ..ports.publisher import (
    ImageStorage,
    PhotoUrlPublisher,
    VideoFilePublisher,
    VideoUrlPublisher,
)

WebhookHandler = Callable[[WebhookPayload], Awaitable[PublishResponse]]


class TikTokPublishingService:
    """Orchestre les flux vidéo/photo/carrousel et webhook sur des abstractions."""

    def __init__(
        self,
        video_url_publisher: VideoUrlPublisher,
        video_file_publisher: VideoFilePublisher,
        photo_url_publisher: PhotoUrlPublisher,
        image_storage: ImageStorage,
    ) -> None:
        self._video_url = video_url_publisher
        self._video_file = video_file_publisher
        self._photo_url = photo_url_publisher
        self._image_storage = image_storage
        # Registre OCP : ajouter un content_type ne modifie pas la logique de dispatch.
        self._webhook_handlers: dict[str, WebhookHandler] = {
            "video": self._handle_video_webhook,
            "carousel": self._handle_photo_webhook,
        }

    def register_webhook_handler(self, content_type: str, handler: WebhookHandler) -> None:
        self._webhook_handlers[content_type] = handler

    async def publish_video_url(self, request: PublishVideoRequest) -> PublishResponse:
        return await self._video_url.publish_video_url(request)

    async def publish_video_file(
        self,
        video_bytes: bytes,
        content_type: str,
        description: str | None,
        privacy_level: PrivacyLevel,
    ) -> PublishResponse:
        return await self._video_file.publish_video_file(
            video_bytes=video_bytes,
            content_type=content_type,
            description=description,
            privacy_level=privacy_level,
        )

    async def publish_photo_urls(self, request: PublishCarouselRequest) -> PublishResponse:
        return await self._photo_url.publish_photo_urls(request)

    async def publish_local_photos(
        self,
        images_data: list[bytes],
        title: str | None,
        description: str | None,
        privacy_level: PrivacyLevel,
    ) -> PublishResponse:
        if not images_data:
            raise MediaValidationError("Aucune image fournie.")
        if len(images_data) > MAX_PHOTOS_PER_POST:
            raise MediaValidationError(
                f"Maximum {MAX_PHOTOS_PER_POST} images par publication."
            )
        validate_utf16_limit(title, MAX_PHOTO_TITLE_UTF16, "title")
        validate_utf16_limit(description, MAX_PHOTO_DESCRIPTION_UTF16, "description")

        # TikTok Photo API exige PULL_FROM_URL : on stocke donc les images en local
        # pour obtenir des URLs HTTPS publiques temporaires avant d'appeler l'API.
        public_urls = [
            self._image_storage.store_for_public_fetch(raw)[1] for raw in images_data
        ]
        request = PublishCarouselRequest(
            images=public_urls,
            title=title,
            description=description,
            privacy_level=privacy_level,
        )
        return await self._photo_url.publish_photo_urls(request)

    async def handle_webhook(self, payload: WebhookPayload) -> PublishResponse:
        """Dispatch le webhook vers le handler enregistré pour `content_type`."""
        handler = self._webhook_handlers.get(payload.content_type)
        if handler is None:
            raise MediaValidationError(
                f"Type de webhook non supporté: {payload.content_type}"
            )
        return await handler(payload)

    async def _handle_video_webhook(self, payload: WebhookPayload) -> PublishResponse:
        return await self._video_url.publish_video_url(
            PublishVideoRequest(
                video_url=payload.video_url,
                description=payload.description,
                privacy_level=payload.privacy_level,
            )
        )

    async def _handle_photo_webhook(self, payload: WebhookPayload) -> PublishResponse:
        return await self._photo_url.publish_photo_urls(
            PublishCarouselRequest(
                images=payload.images,
                title=payload.title,
                description=payload.description,
                privacy_level=payload.privacy_level,
            )
        )
