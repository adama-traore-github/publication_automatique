"""Routes système : santé, vérification TikTok, pages légales, OAuth & médias."""

from __future__ import annotations

import html
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse

from .. import models
from ..core.config import BASE_DIR, Settings
from ..core.security import get_settings
from ..dependencies import get_image_storage, get_tiktok_oauth
from ..ports.publisher import ImageStorage, OAuthCodeExchanger

router = APIRouter(tags=["system"])

TIKTOK_VERIFY_FILE_RE = re.compile(r"^tiktok[A-Za-z0-9]{16,64}\.txt$")

MEDIA_CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}


@router.get("/", response_class=HTMLResponse)
async def home():
    return """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Social Publisher</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.6">
  <h1>Social Publisher</h1>
  <p>Application de publication de vidéos, d'images uniques et de carrousels photo sur vos comptes TikTok et Pages Facebook via les API officielles.</p>
  <p>
    <a href="/terms">Conditions d'utilisation</a> ·
    <a href="/privacy">Politique de confidentialité</a> ·
    <a href="/health">Statut API</a>
  </p>
</body>
</html>"""


# Route de vérification de domaine exigée par TikTok (format strict anti path traversal)
@router.get("/tiktok{token}.txt", response_class=PlainTextResponse)
async def tiktok_verification(token: str):
    filename = f"tiktok{token}.txt"
    if not TIKTOK_VERIFY_FILE_RE.match(filename):
        raise HTTPException(status_code=404, detail="Not found")
    root = BASE_DIR.resolve()
    candidate = (root / filename).resolve()
    if candidate.parent != root or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Verification file not found")
    return candidate.read_text(encoding="utf-8")


@router.get("/health", response_model=models.HealthResponse)
async def health(settings: Settings = Depends(get_settings)):
    return models.HealthResponse(
        status="ok",
        tiktok_token_configured=settings.is_tiktok_configured,
        facebook_configured=settings.is_facebook_configured,
        api_key_configured=settings.is_api_key_configured,
        public_base_url_configured=settings.is_public_base_url_valid,
    )


@router.get("/terms", response_class=HTMLResponse)
async def terms_of_service():
    return """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Conditions d'utilisation - Social Publisher</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.6">
  <h1>Conditions d'utilisation</h1>
  <p>Ce service permet de publier des vidéos, des images et des carrousels photo vers TikTok et Facebook via leurs API officielles.</p>
  <h2>1. Utilisation autorisée</h2>
  <p>L'utilisateur s'engage à ne publier que des contenus dont il détient les droits et conformes aux règles communautaires des plateformes cibles.</p>
  <h2>2. Connexion aux plateformes</h2>
  <p>L'authentification TikTok repose sur OAuth 2.0 (Login Kit). L'utilisateur peut révoquer l'accès à tout moment depuis les paramètres de son compte.</p>
  <h2>3. Responsabilité</h2>
  <p>Le service est fourni « en l'état » et n'est affilié ni à TikTok/ByteDance ni à Meta.</p>
</body>
</html>"""


@router.get("/privacy", response_class=HTMLResponse)
async def privacy_policy():
    return """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Politique de confidentialité - Social Publisher</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.6">
  <h1>Politique de confidentialité</h1>
  <p>Cette page décrit comment ce service traite les données lors de l'utilisation des API TikTok et Meta.</p>
  <h2>1. Données traitées</h2>
  <ul>
    <li>Identifiant de compte (<code>open_id</code> / <code>page_id</code>) et jetons nécessaires à la publication.</li>
    <li>Médias (vidéos, images) et légendes soumis volontairement par l'utilisateur.</li>
  </ul>
  <h2>2. Finalité et conservation</h2>
  <p>Les jetons servent uniquement à publier les contenus demandés. Les images uploadées temporairement pour <code>PULL_FROM_URL</code> sont supprimées automatiquement après expiration (30 minutes par défaut). Aucune donnée n'est vendue ni partagée avec des tiers.</p>
  <h2>3. Révocation</h2>
  <p>Vous pouvez révoquer l'autorisation à tout moment dans les paramètres de sécurité de votre compte TikTok ou Meta.</p>
</body>
</html>"""


@router.get("/auth/callback", response_class=HTMLResponse)
async def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    oauth: OAuthCodeExchanger = Depends(get_tiktok_oauth),
):
    if error:
        return HTMLResponse(
            content=(
                f"<h1>Connexion TikTok annulée</h1>"
                f"<p>{html.escape(error)}: {html.escape(error_description or 'Autorisation refusée.')}</p>"
            ),
            status_code=400,
        )
    if not code:
        raise HTTPException(status_code=400, detail="Paramètre 'code' manquant.")

    redirect_uri = settings.resolved_redirect_uri()
    if not redirect_uri:
        raise HTTPException(
            status_code=503,
            detail="TIKTOK_REDIRECT_URI ou PUBLIC_BASE_URL HTTPS manquant.",
        )

    # Échappe systématiquement les valeurs dynamiques (html.escape) contre les attaques XSS
    token_data = await oauth.exchange_code(code=code, redirect_uri=redirect_uri)
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'>"
            "<title>Connexion TikTok réussie</title></head>"
            "<body style='font-family:sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem'>"
            "<h1>Connexion TikTok réussie</h1>"
            f"<p><strong>open_id :</strong> <code>{html.escape(str(token_data.get('open_id', '')))}</code></p>"
            f"<p><strong>scopes :</strong> <code>{html.escape(str(token_data.get('scope', '')))}</code></p>"
            f"<p><strong>state :</strong> <code>{html.escape(state or '')}</code></p>"
            "<p>Par sécurité, les tokens d'accès et de rafraîchissement ne sont jamais affichés dans le navigateur.</p>"
            "</body></html>"
        )
    )


# Sert temporairement les images converties pour TikTok PULL_FROM_URL
@router.get("/media/{filename}")
async def serve_temp_media(
    filename: str,
    storage: ImageStorage = Depends(get_image_storage),
):
    path = storage.resolve(filename)
    if path is None:
        raise HTTPException(status_code=404, detail="Média introuvable ou expiré.")
    return FileResponse(
        path,
        media_type=MEDIA_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream"),
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=300",
        },
    )
