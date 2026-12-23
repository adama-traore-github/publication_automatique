"""Rafraîchit le TikTok access token via le refresh token.

Usage :
    python refresh_token.py

Lit TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN
(depuis .env si le fichier existe, sinon variables d'environnement),
appelle https://open.tiktokapis.com/v2/oauth/token/ avec
grant_type=refresh_token, puis affiche les nouveaux tokens et les met
à jour dans tokens.json.

⚠️ Le refresh token tourne : sauvegarde toujours le dernier refresh_token
renvoyé dans TIKTOK_REFRESH_TOKEN (ou dans tokens.json) avant le prochain rafraîchissement.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlencode

import httpx

TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TOKENS_FILE = Path(__file__).resolve().parent / "tokens.json"
ENV_FILE = Path(__file__).resolve().parent / ".env"


def _load_env() -> None:
    """Charge les clés de .env sans écraser les variables d'environnement."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"\''))


def _refresh_token() -> dict[str, object]:
    """Échange le refresh_token courant contre un nouvel access_token (+ rotation)."""
    params = {
        "client_key": os.environ["TIKTOK_CLIENT_KEY"],
        "client_secret": os.environ["TIKTOK_CLIENT_SECRET"],
        "grant_type": "refresh_token",
        "refresh_token": os.environ["TIKTOK_REFRESH_TOKEN"],
    }
    resp = httpx.post(
        TOKEN_URL,
        data=urlencode(params),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    error = data.get("error")
    if error:
        raise RuntimeError(f"OAuth error: {error} - {data.get('error_description', '')}")
    return data


def main() -> None:
    _load_env()

    missing = [
        key
        for key in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REFRESH_TOKEN")
        if not os.getenv(key)
    ]
    if missing:
        raise SystemExit(
            "Variables manquantes dans l'environnement : " + ", ".join(missing)
        )

    data = _refresh_token()
    access_token = data["access_token"]
    new_refresh = data.get("refresh_token", os.environ["TIKTOK_REFRESH_TOKEN"])
    expires_in = data.get("expires_in")
    refresh_expires_in = data.get("refresh_token_expires_in")

    # Attention : affiche les tokens en clair — ne jamais rediriger cette sortie vers des logs publics
    print("access_token =", access_token)
    print("refresh_token =", new_refresh)
    print("expires_in =", expires_in, "s")
    print("refresh_token_expires_in =", refresh_expires_in, "s")

    # Sauvegarde courante pour ne pas perdre le nouveau refresh token.
    tokens = {
        "TIKTOK_ACCESS_TOKEN": access_token,
        "TIKTOK_REFRESH_TOKEN": new_refresh,
    }
    if data.get("open_id"):
        tokens["TIKTOK_OPEN_ID"] = data["open_id"]
    TOKENS_FILE.write_text(
        json.dumps(tokens, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Tokens sauvegardés dans {TOKENS_FILE.name}")

    print("\nÀ mettre à jour dans .env :")
    print(f"TIKTOK_ACCESS_TOKEN={access_token}")
    print(f"TIKTOK_REFRESH_TOKEN={new_refresh}")


if __name__ == "__main__":
    main()