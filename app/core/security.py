"""Contrôle d'accès API fail-closed par clé secrète."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException

from .config import Settings, load_settings


def get_settings() -> Settings:
    """Fournit la configuration active (facilement surchargeable dans les tests)."""
    return load_settings()


def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Valide l'en-tête `X-API-Key` en temps constant (fail-closed)."""
    # Fail-closed : si API_KEY n'est pas définie sur le serveur, aucune route protégée ne répond
    if not settings.is_api_key_configured:
        raise HTTPException(
            status_code=503,
            detail="API_KEY non configurée côté serveur.",
        )
    # compare_digest évite les attaques par mesure de temps (timing attacks)
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Clé API invalide ou manquante.")
