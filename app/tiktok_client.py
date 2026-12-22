"""Client API TikTok.

Encapsule les appels à l'API Content Posting et OAuth v2 de TikTok.
Docs : https://developers.tiktok.com/doc/content-posting-api-get-started
"""

import os
from typing import Any

import httpx

SINGLE_CHUNK_MAX_BYTES = 64 * 1024 * 1024  # 64 Mo max en 1 chunk
DEFAULT_CHUNK_BYTES = 10 * 1024 * 1024  # 10 Mo par chunk au-delà de 64 Mo


class TikTokApiError(Exception):
    """Erreur levée lors d'un appel à l'API TikTok (sans exposition de secrets)."""


def compute_video_chunks(video_size: int) -> tuple[int, int]:
    """Calcule `(chunk_size, total_chunk_count)` selon les règles TikTok FILE_UPLOAD.

    - <= 64 Mo : 1 seul chunk (`chunk_size = video_size`, `total_chunk_count = 1`)
    - > 64 Mo  : chunks de 10 Mo, `total_chunk_count = floor(video_size / chunk_size)`
                 (le dernier chunk absorbe le reliquat).
    """
    if video_size <= 0:
        raise TikTokApiError("La taille de la vidéo doit être strictement positive.")
    if video_size <= SINGLE_CHUNK_MAX_BYTES:
        return video_size, 1
    chunk_size = DEFAULT_CHUNK_BYTES
    total_chunk_count = video_size // chunk_size
    if total_chunk_count > 1000:
        raise TikTokApiError("Vidéo trop volumineuse (max 1000 chunks TikTok).")
    return chunk_size, total_chunk_count


class TikTokClient:
    """Client pour l'API Content Posting de TikTok."""

    BASE_URL = "https://open.tiktokapis.com/v2"

    def __init__(self, access_token: str | None = None) -> None:
        self.access_token = (access_token or os.getenv("TIKTOK_ACCESS_TOKEN", "")).strip()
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
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.request(
                    method,
                    url,
                    headers=self._headers(),
                    json=json,
                )
        except httpx.HTTPError as exc:
            raise TikTokApiError(
                f"Erreur réseau lors de l'appel TikTok {path}: {exc.__class__.__name__}"
            ) from exc

        if resp.status_code >= 400:
            error_detail = _safe_error_summary(resp)
            raise TikTokApiError(
                f"TikTok API {path} a retourné {resp.status_code}: {error_detail}"
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise TikTokApiError(
                f"Réponse JSON invalide de TikTok API {path}."
            ) from exc

        error = data.get("error", {}) if isinstance(data, dict) else {}
        if error.get("code", "ok") != "ok":
            raise TikTokApiError(
                f"TikTok API {path} a échoué: {error.get('code')} - {error.get('message')}"
            )
        return data

    async def upload_video_bytes(
        self,
        upload_url: str,
        video_bytes: bytes,
        content_type: str,
        chunk_size: int,
        total_chunk_count: int,
    ) -> None:
        """Envoie les octets d'une vidéo vers l'`upload_url` TikTok via PUT par chunks."""
        video_size = len(video_bytes)
        async with httpx.AsyncClient(timeout=120) as client:
            for index in range(total_chunk_count):
                start = index * chunk_size
                is_last = index == total_chunk_count - 1
                end_exclusive = video_size if is_last else start + chunk_size
                chunk = video_bytes[start:end_exclusive]
                last_byte = end_exclusive - 1
                headers = {
                    "Content-Type": content_type,
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{last_byte}/{video_size}",
                }
                try:
                    resp = await client.put(upload_url, headers=headers, content=chunk)
                except httpx.HTTPError as exc:
                    raise TikTokApiError(
                        f"Erreur réseau pendant l'upload chunk {index + 1}/{total_chunk_count}: {exc.__class__.__name__}"
                    ) from exc

                if resp.status_code not in (200, 201, 206):
                    raise TikTokApiError(
                        f"Échec upload vidéo TikTok (chunk {index + 1}/{total_chunk_count}): HTTP {resp.status_code}"
                    )


def _safe_error_summary(resp: httpx.Response) -> str:
    """Extrait code/message TikTok sans journaliser des payloads sensibles."""
    try:
        body = resp.json()
    except ValueError:
        return "réponse non-JSON"
    err = body.get("error", {}) if isinstance(body, dict) else {}
    code = err.get("code", "unknown")
    message = err.get("message", "")
    return f"{code} - {message}" if message else str(code)


async def exchange_oauth_code(code: str, redirect_uri: str) -> dict[str, Any]:
    """Échange un code OAuth TikTok contre des tokens (sans exposer les secrets)."""
    client_key = os.getenv("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = os.getenv("TIKTOK_CLIENT_SECRET", "").strip()
    if not client_key or not client_secret:
        raise TikTokApiError(
            "TIKTOK_CLIENT_KEY ou TIKTOK_CLIENT_SECRET manquant côté serveur."
        )
    payload = {
        "client_key": client_key,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{TikTokClient.BASE_URL}/oauth/token/",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data=payload,
            )
    except httpx.HTTPError as exc:
        raise TikTokApiError(
            f"Erreur réseau lors de l'échange OAuth: {exc.__class__.__name__}"
        ) from exc

    if resp.status_code >= 400:
        raise TikTokApiError(
            f"Échec OAuth TikTok (HTTP {resp.status_code}): {_safe_error_summary(resp)}"
        )
    data = resp.json()
    if "access_token" not in data:
        raise TikTokApiError(
            f"Réponse OAuth invalide: {data.get('error', 'missing_access_token')}"
        )
    return data


def get_client() -> TikTokClient:
    """Renvoie une instance du client TikTok."""
    return TikTokClient()
