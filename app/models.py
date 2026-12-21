"""Modèles Pydantic pour les requêtes de publication."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator


class PrivacyLevel(str, Enum):
    """Niveaux de confidentialité supportés par TikTok."""

    PUBLIC = "PUBLIC_TO_EVERYONE"
    FRIENDS = "MUTUAL_FOLLOW_FRIENDS"
    FOLLOWERS = "FOLLOWER_OF_CREATOR"
    PRIVATE = "SELF_ONLY"


class PublishVideoRequest(BaseModel):
    """Requête de publication d'une vidéo."""

    video_url: HttpUrl = Field(..., description="URL publique de la vidéo")
    description: str | None = Field(
        None,
        max_length=2200,
        description="Légende / caption de la vidéo",
    )
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE


class PublishCarouselRequest(BaseModel):
    """Requête de publication d'un carrousel d'images."""

    images: list[HttpUrl] = Field(
        ...,
        min_length=1,
        max_length=35,
        description="URLs publiques des images (1 à 35)",
    )
    title: str = Field(..., min_length=1, max_length=2200, description="Titre de la publication")
    description: str | None = Field(
        None,
        max_length=2200,
        description="Description / complément au titre (caption)",
    )
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE


class WebhookPayload(BaseModel):
    """Payload générique reçu par le webhook.

    Le champ `content_type` décide si on publie une vidéo ou un carrousel.
    """

    content_type: Literal["video", "carousel", "carrousel"]
    video_url: HttpUrl | None = None
    images: list[HttpUrl] | None = None
    title: str | None = Field(None, max_length=2200, description="Titre de la publication (requis pour les carrousels)")
    description: str | None = Field(None, max_length=2200, description="Description / complément au titre (caption)")
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE

    @field_validator("content_type", mode="before")
    @classmethod
    def normalize_content_type(cls, value: object) -> object:
        """Accepte la variante française "carrousel" et la normalise."""
        if isinstance(value, str):
            value = value.strip().lower()
            if value == "carrousel":
                return "carousel"
        return value

    @model_validator(mode="after")
    def validate_media_fields(self) -> "WebhookPayload":
        """Vérifie la cohérence entre le type et les champs media."""
        if self.content_type == "video":
            if self.video_url is None:
                raise ValueError(
                    "Un webhook de type 'video' requiert le champ 'video_url'."
                )
            if self.images is not None:
                raise ValueError(
                    "Un webhook de type 'video' ne doit pas contenir 'images'."
                )
        else:
            if not self.images:
                raise ValueError(
                    "Un webhook de type 'carousel' requiert au moins une URL dans 'images'."
                )
            if self.video_url is not None:
                raise ValueError(
                    "Un webhook de type 'carousel' ne doit pas contenir 'video_url'."
                )
            if not self.title:
                raise ValueError(
                    "Un webhook de type 'carousel' requiert un 'title'."
                )
        return self


class PublishResponse(BaseModel):
    """Réponse après publication (ou initiation d'upload)."""

    publish_id: str | None = None
    status: str
    detail: str | None = None


class HealthResponse(BaseModel):
    status: str
    tiktok_token_configured: bool
