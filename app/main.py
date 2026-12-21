"""FastAPI application entry point."""

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pathlib import Path

from . import models, services
from .tiktok_client import get_client, TikTokApiError

app = FastAPI(title="TikTok Publisher API", version="0.1.0")

VERIFICATION_FILE = Path(__file__).resolve().parent.parent / "tiktokC6vpwFRaaGXIf0C4rdx84gIrOIZoLaQI.txt"


@app.get("/tiktokC6vpwFRaaGXIf0C4rdx84gIrOIZoLaQI.txt", response_class=PlainTextResponse)
async def tiktok_verification():
    """Sert le fichier de vérification de domaine TikTok."""
    if not VERIFICATION_FILE.exists():
        raise HTTPException(status_code=404, detail="Verification file not found")
    return VERIFICATION_FILE.read_text()


def _token_configured() -> bool:
    try:
        get_client()
        return True
    except TikTokApiError:
        return False


@app.get("/health", response_model=models.HealthResponse)
async def health():
    return models.HealthResponse(
        status="ok", tiktok_token_configured=_token_configured()
    )


@app.post("/publish/video", response_model=models.PublishResponse)
async def publish_video(request: models.PublishVideoRequest):
    try:
        client = get_client()
        result = await services.publish_video(request, client)
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return models.PublishResponse(**result)


@app.post("/publish/carousel", response_model=models.PublishResponse)
async def publish_carousel(request: models.PublishCarouselRequest):
    try:
        client = get_client()
        result = await services.publish_carousel(request, client)
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return models.PublishResponse(**result)


@app.post("/webhook")
async def handle_webhook(payload: models.WebhookPayload):
    """Endpoint de webhook générique : délègue à la bonne route selon content_type.

    "carrousel" est déjà normalisé en "carousel" par le modèle.
    """
    if payload.content_type == "video":
        result = await services.publish_video(
            models.PublishVideoRequest(
                video_url=payload.video_url,
                description=payload.description,
                privacy_level=payload.privacy_level,
            ),
            get_client(),
        )
    else:
        result = await services.publish_carousel(
            models.PublishCarouselRequest(
                images=payload.images,
                title=payload.title,
                description=payload.description,
                privacy_level=payload.privacy_level,
            ),
            get_client(),
        )
    return {"received": True, "content_type": payload.content_type, "result": result}
