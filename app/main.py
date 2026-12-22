"""Point d'entrée de l'API FastAPI tchatoo (TikTok Publisher)."""

from __future__ import annotations

import html
import os
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse

from . import models, services
from .facebook_client import (
    MAX_FB_CAROUSEL_PHOTOS,
    MAX_FB_PHOTO_BYTES,
    FacebookApiError,
    get_facebook_client,
)
from .media_store import (
    MAX_IMAGE_BYTES,
    MediaValidationError,
    get_public_base_url,
    resolve_media_path,
    validate_image_bytes,
)
from .services.publisher import ALLOWED_VIDEO_CONTENT_TYPES, MAX_VIDEO_BYTES
from .tiktok_client import TikTokApiError, exchange_oauth_code, get_client

app = FastAPI(title="tchatoo - TikTok Publisher API", version="0.2.0")

VERIFICATION_FILE = (
    Path(__file__).resolve().parent.parent / "tiktokC6vpwFRaaGXIf0C4rdx84gIrOIZoLaQI.txt"
)
EXTENSION_VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
MEDIA_CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}


def _require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """Protège les endpoints de publication en fail-closed."""
    expected = os.getenv("API_KEY", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="API_KEY non configurée côté serveur.",
        )
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Clé API invalide ou manquante.")


def _token_configured() -> bool:
    try:
        get_client()
        return True
    except TikTokApiError:
        return False


def _public_base_url_configured() -> bool:
    try:
        get_public_base_url()
        return True
    except MediaValidationError:
        return False


def _facebook_configured() -> bool:
    try:
        get_facebook_client()
        return True
    except FacebookApiError:
        return False


def _resolve_video_content_type(file: UploadFile) -> str:
    """Détermine et valide le type MIME vidéo accepté par TikTok."""
    ct = (file.content_type or "").split(";", 1)[0].strip().lower()
    if ct in ALLOWED_VIDEO_CONTENT_TYPES:
        return ct
    ext = Path(file.filename or "").suffix.lower()
    if ext in EXTENSION_VIDEO_TYPES:
        return EXTENSION_VIDEO_TYPES[ext]
    raise HTTPException(
        status_code=415,
        detail="Format vidéo non supporté. Utilise MP4, MOV ou WebM.",
    )


async def _read_upload_limited(upload: UploadFile, max_bytes: int, label: str) -> bytes:
    """Lit un fichier uploadé en mémoire avec plafond strict anti-OOM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"{label} dépasse la taille maximale autorisée ({max_bytes // (1024 * 1024)} Mo).",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@app.get("/tiktokC6vpwFRaaGXIf0C4rdx84gIrOIZoLaQI.txt", response_class=PlainTextResponse)
async def tiktok_verification():
    """Sert le fichier de vérification de domaine TikTok."""
    if not VERIFICATION_FILE.exists():
        raise HTTPException(status_code=404, detail="Verification file not found")
    return VERIFICATION_FILE.read_text(encoding="utf-8")


@app.get("/health", response_model=models.HealthResponse)
async def health():
    return models.HealthResponse(
        status="ok",
        tiktok_token_configured=_token_configured(),
        facebook_configured=_facebook_configured(),
        api_key_configured=bool(os.getenv("API_KEY", "").strip()),
        public_base_url_configured=_public_base_url_configured(),
    )


@app.get("/terms", response_class=HTMLResponse)
async def terms_of_service():
    """Page Conditions d'utilisation requise par TikTok for Developers."""
    return """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Conditions d'utilisation - tchatoo</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.6">
  <h1>Conditions d'utilisation — tchatoo</h1>
  <p><strong>tchatoo</strong> est un outil de publication de vidéos, d'images et de carrousels photo vers TikTok via l'API officielle TikTok Content Posting.</p>
  <h2>1. Utilisation autorisée</h2>
  <p>L'utilisateur s'engage à ne publier que des contenus dont il détient les droits et conformes aux règles communautaires de TikTok.</p>
  <h2>2. Connexion TikTok</h2>
  <p>L'authentification repose sur OAuth 2.0 (Login Kit). L'utilisateur peut révoquer l'accès à tout moment depuis les paramètres de son compte TikTok.</p>
  <h2>3. Responsabilité</h2>
  <p>Le service est fourni « en l'état ». tchatoo n'est pas affilié à TikTok ni à ByteDance.</p>
</body>
</html>"""


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_policy():
    """Page Politique de confidentialité requise par TikTok for Developers."""
    return """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Politique de confidentialité - tchatoo</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.6">
  <h1>Politique de confidentialité — tchatoo</h1>
  <p>Cette page décrit comment <strong>tchatoo</strong> traite les données lors de l'utilisation de l'API TikTok.</p>
  <h2>1. Données traitées</h2>
  <ul>
    <li>Identifiant de compte TikTok (<code>open_id</code>) et jetons OAuth nécessaires à la publication.</li>
    <li>Médias (vidéos, images) et légendes soumis volontairement par l'utilisateur.</li>
  </ul>
  <h2>2. Finalité et conservation</h2>
  <p>Les jetons servent uniquement à publier les contenus demandés. Les images uploadées temporairement pour <code>PULL_FROM_URL</code> sont supprimées automatiquement après expiration (30 minutes par défaut). Aucune donnée n'est vendue ni partagée avec des tiers.</p>
  <h2>3. Révocation</h2>
  <p>Vous pouvez révoquer l'autorisation de tchatoo à tout moment dans TikTok (Paramètres → Sécurité → Autorisations des applications).</p>
</body>
</html>"""


@app.get("/auth/callback", response_class=HTMLResponse)
async def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
):
    """Callback OAuth Login Kit. N'affiche jamais les tokens secrets dans la réponse."""
    if error:
        safe_err = html.escape(error)
        safe_desc = html.escape(error_description or "Autorisation refusée.")
        return HTMLResponse(
            content=f"<h1>Connexion TikTok annulée</h1><p>{safe_err}: {safe_desc}</p>",
            status_code=400,
        )
    if not code:
        raise HTTPException(status_code=400, detail="Paramètre 'code' manquant.")

    redirect_uri = os.getenv("TIKTOK_REDIRECT_URI", "").strip()
    if not redirect_uri:
        try:
            redirect_uri = f"{get_public_base_url()}/auth/callback"
        except MediaValidationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    try:
        token_data = await exchange_oauth_code(code=code, redirect_uri=redirect_uri)
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    safe_open_id = html.escape(str(token_data.get("open_id", "")))
    safe_scope = html.escape(str(token_data.get("scope", "")))
    safe_state = html.escape(state or "")
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'>"
            "<title>Connexion TikTok réussie</title></head>"
            "<body style='font-family:sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem'>"
            "<h1>Connexion TikTok réussie</h1>"
            f"<p><strong>open_id :</strong> <code>{safe_open_id}</code></p>"
            f"<p><strong>scopes :</strong> <code>{safe_scope}</code></p>"
            f"<p><strong>state :</strong> <code>{safe_state}</code></p>"
            "<p>Par sécurité, les tokens d'accès et de rafraîchissement ne sont jamais affichés dans le navigateur.</p>"
            "</body></html>"
        )
    )


@app.get("/media/{filename}")
async def serve_temp_media(filename: str):
    """Sert temporairement une image validée pour TikTok PULL_FROM_URL."""
    path = resolve_media_path(filename)
    if path is None:
        raise HTTPException(status_code=404, detail="Média introuvable ou expiré.")
    media_type = MEDIA_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=300",
        },
    )


@app.post(
    "/publish/video",
    response_model=models.PublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def publish_video(request: models.PublishVideoRequest):
    """Publie une vidéo à partir d'une URL publique vérifiée (PULL_FROM_URL)."""
    try:
        client = get_client()
        result = await services.publish_video(request, client)
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.PublishResponse(**result)


@app.post(
    "/publish/video/upload",
    response_model=models.PublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def publish_video_upload(
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    privacy_level: models.PrivacyLevel = Form(default=models.PrivacyLevel.PRIVATE),
):
    """Publie une vidéo envoyée depuis le local via TikTok FILE_UPLOAD."""
    content_type = _resolve_video_content_type(file)
    video_bytes = await _read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo")
    try:
        client = get_client()
        result = await services.publish_video_file(
            video_bytes=video_bytes,
            content_type=content_type,
            description=description,
            privacy_level=privacy_level,
            client=client,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.PublishResponse(**result)


@app.post(
    "/publish/carousel",
    response_model=models.PublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def publish_carousel(request: models.PublishCarouselRequest):
    """Publie une image unique ou un carrousel (1 à 35) depuis des URLs vérifiées."""
    try:
        client = get_client()
        result = await services.publish_carousel(request, client)
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.PublishResponse(**result)


@app.post(
    "/publish/photos/upload",
    response_model=models.PublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def publish_photos_upload(
    files: list[UploadFile] = File(...),
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    privacy_level: models.PrivacyLevel = Form(default=models.PrivacyLevel.PRIVATE),
):
    """Publie 1 image ou un carrousel (2-35) depuis le local.

    Les images sont validées, converties en JPEG si besoin, exposées
    temporairement sur PUBLIC_BASE_URL (domaine vérifié) puis transmises à TikTok.
    """
    if len(files) > models.MAX_PHOTOS_PER_POST:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {models.MAX_PHOTOS_PER_POST} images par publication.",
        )
    images_data = [
        await _read_upload_limited(f, MAX_IMAGE_BYTES, f"L'image '{f.filename or 'upload'}'")
        for f in files
    ]
    try:
        client = get_client()
        result = await services.publish_photos_from_bytes(
            images_data=images_data,
            title=title,
            description=description,
            privacy_level=privacy_level,
            client=client,
        )
    except (MediaValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.PublishResponse(**result)


@app.post("/webhook", dependencies=[Depends(_require_api_key)])
async def handle_webhook(payload: models.WebhookPayload):
    """Webhook générique (URLs vérifiées) protégé par X-API-Key."""
    try:
        client = get_client()
        if payload.content_type == "video":
            result = await services.publish_video(
                models.PublishVideoRequest(
                    video_url=payload.video_url,
                    description=payload.description,
                    privacy_level=payload.privacy_level,
                ),
                client,
            )
        else:
            result = await services.publish_carousel(
                models.PublishCarouselRequest(
                    images=payload.images,
                    title=payload.title,
                    description=payload.description,
                    privacy_level=payload.privacy_level,
                ),
                client,
            )
    except TikTokApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"received": True, "content_type": payload.content_type, "result": result}


# --- Facebook Pages (Meta Graph API) ---


@app.get(
    "/facebook/pages",
    response_model=list[models.FacebookPageInfo],
    dependencies=[Depends(_require_api_key)],
)
async def facebook_list_pages():
    """Liste les Pages Facebook accessibles par le System User (sans tokens)."""
    try:
        client = get_facebook_client()
        pages = await client.list_pages()
    except FacebookApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [models.FacebookPageInfo(**p) for p in pages]


@app.post(
    "/facebook/publish/text",
    response_model=models.FacebookPublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def facebook_publish_text(request: models.FacebookTextRequest):
    """Publie un texte (avec lien optionnel) sur une Page Facebook."""
    try:
        client = get_facebook_client()
        result = await client.publish_text(
            message=request.message,
            link=str(request.link) if request.link else None,
            page_id=request.page_id,
        )
    except FacebookApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.FacebookPublishResponse(**result)


@app.post(
    "/facebook/publish/photos/upload",
    response_model=models.FacebookPublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def facebook_publish_photos(
    files: list[UploadFile] = File(...),
    caption: str | None = Form(default=None),
    page_id: str | None = Form(default=None),
):
    """Publie 1 image ou un carrousel (2 à 10 images) sur une Page Facebook."""
    if len(files) > MAX_FB_CAROUSEL_PHOTOS:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {MAX_FB_CAROUSEL_PHOTOS} images par post Facebook.",
        )
    prepared: list[tuple[bytes, str, str]] = []
    for idx, f in enumerate(files, start=1):
        raw = await _read_upload_limited(
            f, MAX_FB_PHOTO_BYTES, f"L'image '{f.filename or f'photo_{idx}'}'"
        )
        try:
            ext, mime = validate_image_bytes(raw, max_bytes=MAX_FB_PHOTO_BYTES)
        except MediaValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        prepared.append((raw, f"photo_{idx}.{ext}", mime))
    try:
        client = get_facebook_client()
        result = await client.publish_photos(
            prepared,
            caption=caption,
            page_id=page_id,
        )
    except FacebookApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.FacebookPublishResponse(**result)


@app.post(
    "/facebook/publish/video/upload",
    response_model=models.FacebookPublishResponse,
    dependencies=[Depends(_require_api_key)],
)
async def facebook_publish_video(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    page_id: str | None = Form(default=None),
):
    """Publie une vidéo locale sur une Page Facebook."""
    content_type = _resolve_video_content_type(file)
    video_bytes = await _read_upload_limited(file, MAX_VIDEO_BYTES, "La vidéo")
    ext = {"video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm"}[
        content_type
    ]
    try:
        client = get_facebook_client()
        result = await client.publish_video(
            video_bytes=video_bytes,
            filename=f"video.{ext}",
            content_type=content_type,
            title=title,
            description=description,
            page_id=page_id,
        )
    except FacebookApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return models.FacebookPublishResponse(**result)
