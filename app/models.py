"""Modèles Pydantic pour les requêtes de publication."""

from enum import Enum
import time
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

MAX_VIDEO_TITLE_UTF16 = 2200
MAX_PHOTO_TITLE_UTF16 = 90
MAX_PHOTO_DESCRIPTION_UTF16 = 4000
MAX_PHOTOS_PER_POST = 35


def utf16_len(value: str) -> int:
    """Calcule la longueur en unités UTF-16 (exigée par l'API TikTok)."""
    # Un emoji compte 2 unités UTF-16 (4 octets en UTF-16-LE) alors que len() renvoie 1
    return len(value.encode("utf-16-le")) // 2


def validate_utf16_limit(value: str | None, limit: int, field_name: str) -> str | None:
    """Valide qu'une chaîne respecte la limite UTF-16 imposée par TikTok."""
    if value is not None and utf16_len(value) > limit:
        raise ValueError(
            f"Le champ '{field_name}' dépasse {limit} caractères UTF-16 (limite TikTok)."
        )
    return value


class PrivacyLevel(str, Enum):
    """Niveaux de confidentialité supportés par TikTok."""

    PUBLIC = "PUBLIC_TO_EVERYONE"
    FRIENDS = "MUTUAL_FOLLOW_FRIENDS"
    FOLLOWERS = "FOLLOWER_OF_CREATOR"
    PRIVATE = "SELF_ONLY"


class PublishVideoRequest(BaseModel):
    """Requête de publication d'une vidéo via URL publique vérifiée."""

    video_url: HttpUrl = Field(..., description="URL publique vérifiée de la vidéo")
    description: str | None = Field(
        None,
        max_length=MAX_VIDEO_TITLE_UTF16,
        description="Légende / caption de la vidéo (max 2200 UTF-16)",
    )
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE

    @field_validator("description")
    @classmethod
    def check_description_utf16(cls, value: str | None) -> str | None:
        return validate_utf16_limit(value, MAX_VIDEO_TITLE_UTF16, "description")


class PublishCarouselRequest(BaseModel):
    """Requête de publication d'une image unique ou d'un carrousel (1 à 35)."""

    images: list[HttpUrl] = Field(
        ...,
        min_length=1,
        max_length=MAX_PHOTOS_PER_POST,
        description="URLs publiques vérifiées des images JPEG/WebP (1 à 35)",
    )
    title: str | None = Field(
        None,
        max_length=MAX_PHOTO_TITLE_UTF16,
        description="Titre court TikTok Photo (max 90 UTF-16)",
    )
    description: str | None = Field(
        None,
        max_length=MAX_PHOTO_DESCRIPTION_UTF16,
        description="Description / caption TikTok Photo (max 4000 UTF-16)",
    )
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE

    @field_validator("title")
    @classmethod
    def check_title_utf16(cls, value: str | None) -> str | None:
        return validate_utf16_limit(value, MAX_PHOTO_TITLE_UTF16, "title")

    @field_validator("description")
    @classmethod
    def check_description_utf16(cls, value: str | None) -> str | None:
        return validate_utf16_limit(value, MAX_PHOTO_DESCRIPTION_UTF16, "description")


class WebhookPayload(BaseModel):
    """Payload générique reçu par le webhook.

    Le champ `content_type` décide si on publie une vidéo ou un post photo/carrousel.
    """

    content_type: Literal["video", "carousel", "carrousel", "image", "photo"]
    video_url: HttpUrl | None = None
    images: list[HttpUrl] | None = None
    title: str | None = Field(
        None,
        max_length=MAX_PHOTO_TITLE_UTF16,
        description="Titre court (photos/carrousels uniquement, max 90 UTF-16)",
    )
    description: str | None = Field(
        None,
        max_length=MAX_PHOTO_DESCRIPTION_UTF16,
        description="Légende / caption (max 2200 vidéo, max 4000 photo)",
    )
    privacy_level: PrivacyLevel = PrivacyLevel.PRIVATE

    @field_validator("content_type", mode="before")
    @classmethod
    def normalize_content_type(cls, value: object) -> object:
        """Normalise les alias français/singuliers vers 'video' ou 'carousel'."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"carrousel", "image", "photo"}:
                return "carousel"
            return normalized
        return value

    @model_validator(mode="after")
    def validate_media_fields(self) -> "WebhookPayload":
        """Vérifie la cohérence entre le type de média et les champs fournis."""
        # Empêche d'envoyer à la fois video_url et images ou un champ manquant
        if self.content_type == "video":
            if self.video_url is None:
                raise ValueError(
                    "Un webhook de type 'video' requiert le champ 'video_url'."
                )
            if self.images is not None:
                raise ValueError(
                    "Un webhook de type 'video' ne doit pas contenir 'images'."
                )
            validate_utf16_limit(self.description, MAX_VIDEO_TITLE_UTF16, "description")
        else:
            if not self.images:
                raise ValueError(
                    "Un webhook photo/carrousel requiert au moins une URL dans 'images'."
                )
            if len(self.images) > MAX_PHOTOS_PER_POST:
                raise ValueError(
                    f"Maximum {MAX_PHOTOS_PER_POST} images par publication TikTok."
                )
            if self.video_url is not None:
                raise ValueError(
                    "Un webhook photo/carrousel ne doit pas contenir 'video_url'."
                )
            validate_utf16_limit(self.title, MAX_PHOTO_TITLE_UTF16, "title")
            validate_utf16_limit(
                self.description, MAX_PHOTO_DESCRIPTION_UTF16, "description"
            )
        return self


class PublishResponse(BaseModel):
    """Réponse après initiation d'une publication TikTok."""

    publish_id: str | None = None
    status: str
    detail: str | None = None


class HealthResponse(BaseModel):
    status: str
    tiktok_token_configured: bool
    facebook_configured: bool
    api_key_configured: bool
    public_base_url_configured: bool


MIN_FB_SCHEDULE_OFFSET_SEC = 10 * 60  # 10 min minimum
MAX_FB_SCHEDULE_OFFSET_SEC = 29 * 24 * 3600  # 29 jours maximum (commun Meta)


def validate_fb_schedule_time(value: int | None) -> int | None:
    """Valide un timestamp Unix de programmation Meta (10 min à 29 jours)."""
    if value is None:
        return None
    now = int(time.time())
    if value < now + MIN_FB_SCHEDULE_OFFSET_SEC:
        raise ValueError(
            "scheduled_publish_time doit être au moins 10 minutes dans le futur (timestamp Unix)."
        )
    if value > now + MAX_FB_SCHEDULE_OFFSET_SEC:
        raise ValueError(
            "scheduled_publish_time ne peut pas dépasser 29 jours dans le futur."
        )
    return value


class FacebookTextRequest(BaseModel):
    """Requête de publication d'un post texte (ou lien) sur une Page Facebook."""

    message: str = Field(..., min_length=1, max_length=63206)
    link: HttpUrl | None = None
    page_id: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique de la Page ou alias défini dans FB_PAGE_ALIASES",
    )
    scheduled_publish_time: int | None = Field(
        default=None,
        description="Timestamp Unix optionnel (10 min à 29 jours dans le futur)",
    )

    @field_validator("scheduled_publish_time")
    @classmethod
    def check_schedule_time(cls, value: int | None) -> int | None:
        return validate_fb_schedule_time(value)


class FacebookPublishResponse(BaseModel):
    """Réponse après publication sur une Page Facebook."""

    post_id: str | None = None
    page_id: str
    detail: str | None = None


class FacebookPageInfo(BaseModel):
    """Informations publiques d'une Page accessible (sans token)."""

    id: str
    name: str | None = None
    tasks: list[str] = Field(default_factory=list)


class FacebookUpdatePostRequest(BaseModel):
    """Requête de modification du texte d'un post Facebook existant."""

    message: str = Field(..., min_length=1, max_length=63206)
    page_id: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{1,40}$",
        description="ID numérique ou alias (déduit du préfixe de post_id si absent)",
    )


class FacebookInsightPoint(BaseModel):
    """Point quotidien retourné par Meta Page Insights."""

    end_time: str
    value: int | float | dict[str, Any] | None = None


class FacebookPageInsightsResponse(BaseModel):
    """Statistiques de base et courbes quotidiennes d'une Page Facebook."""

    page_id: str
    name: str | None = None
    followers_count: int | None = None
    fan_count: int | None = None
    talking_about_count: int | None = None
    days: int
    read_insights_available: bool
    unavailable_metrics: list[str] = Field(default_factory=list)
    insights: dict[str, list[FacebookInsightPoint]] = Field(default_factory=dict)


class FacebookReelInsightsResponse(BaseModel):
    """Métriques détaillées (lectures, temps moyen, rétention) d'un Reel Facebook."""

    video_id: str
    page_id: str
    metrics: dict[str, Any] = Field(default_factory=dict)


class FacebookReelSummary(BaseModel):
    """Résumé d'un Reel publié sur une Page Facebook."""

    id: str
    created_time: str | None = None
    description: str | None = None
    views: int | None = None
    length: float | None = None


class FacebookTokenCheckResponse(BaseModel):
    """Diagnostic du token Meta actif (sans exposer aucun secret)."""

    valid: bool
    granted_permissions: list[str] = Field(default_factory=list)
    read_insights_granted: bool
    pages: list[FacebookPageInfo] = Field(default_factory=list)


JobStatus = Literal["pending", "running", "completed", "failed"]


class PublishJobAcceptedResponse(BaseModel):
    """Réponse HTTP 202 quand une publication est exécutée en arrière-plan."""

    job_id: str
    status: JobStatus = "pending"
    status_url: str
    detail: str = "Publication mise en file d'attente."


class PublishJobStatusResponse(BaseModel):
    """État courant d'un job de publication asynchrone."""

    job_id: str
    status: JobStatus
    created_at: float
    updated_at: float
    result: FacebookPublishResponse | None = None
    error: str | None = None
