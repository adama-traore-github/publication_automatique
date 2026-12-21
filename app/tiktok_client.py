"""Client API TikTok.

Encapsule les appels à l'API Content Posting de TikTok.
Docs : https://developers.tiktok.com/doc/content-posting-api-get-started
"""

import os
from typing import Any

import httpx


class TikTokApiError(Exception):
    """Erreur levée lors d'un appel à l'API TikTok."""


class TikTokClient:
    """Client minimaliste pour l'API Content Posting de TikTok."""

    BASE_URL = "https://open.tiktokapis.com/v2"

    def __init__(self, access_token: str | None = None) -> None:
        self.access_token = access_token or os.getenv("TIKTOK_ACCESS_TOKEN")
        if not self.access_token:
            raise TikTokApiError(
                "TIKTOK_ACCESS_TOKEN manquant. Définis-le dans les variables d'environnement."
            )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }

    async def _request(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.BASE_URL}{path}"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(
                method,
                url,
                headers=self._headers(),
                json=json,
            )
        if resp.status_code >= 400:
            raise TikTokApiError(
                f"TikTok API {path} a retourné {resp.status_code}: {resp.text}"
            )
        data = resp.json()
        error = data.get("error", {})
        if error.get("code", "ok") != "ok":
            raise TikTokApiError(
                f"TikTok API {path} a échoué: {error.get('code')} - {error.get('message')}"
            )
        return data


def get_client() -> TikTokClient:
    """Renvoie une instance du client TikTok."""
    return TikTokClient()
