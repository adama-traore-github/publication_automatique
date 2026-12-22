"""Configuration applicative centralisée et typée."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

GRAPH_VERSION_RE = re.compile(r"^v\d+\.\d+$")
DEFAULT_GRAPH_VERSION = "v22.0"
DEFAULT_MEDIA_TTL_SECONDS = 1800
BASE_DIR = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True, slots=True)
class Settings:
    """Paramètres d'exécution lus depuis l'environnement."""

    api_key: str
    public_base_url: str
    media_dir: Path
    media_ttl_seconds: int
    verification_file: Path

    # TikTok
    tiktok_access_token: str
    tiktok_client_key: str
    tiktok_client_secret: str
    tiktok_redirect_uri: str

    # Facebook / Meta
    fb_system_user_token: str
    fb_page_id: str
    fb_graph_version: str

    @property
    def is_api_key_configured(self) -> bool:
        return bool(self.api_key)

    @property
    def is_tiktok_configured(self) -> bool:
        return bool(self.tiktok_access_token)

    @property
    def is_facebook_configured(self) -> bool:
        return bool(self.fb_system_user_token)

    @property
    def is_public_base_url_valid(self) -> bool:
        if not self.public_base_url:
            return False
        parsed = urlparse(self.public_base_url)
        return parsed.scheme == "https" and bool(parsed.netloc)

    def resolved_redirect_uri(self) -> str:
        if self.tiktok_redirect_uri:
            return self.tiktok_redirect_uri
        if self.is_public_base_url_valid:
            return f"{self.public_base_url}/auth/callback"
        return ""


def load_settings() -> Settings:
    """Charge et normalise les paramètres depuis les variables d'environnement."""
    raw_ttl = os.getenv("MEDIA_TTL_SECONDS", str(DEFAULT_MEDIA_TTL_SECONDS)).strip()
    try:
        ttl = max(60, min(int(raw_ttl), 86400))
    except ValueError:
        ttl = DEFAULT_MEDIA_TTL_SECONDS

    raw_version = os.getenv("FB_GRAPH_VERSION", DEFAULT_GRAPH_VERSION).strip()
    graph_version = raw_version if GRAPH_VERSION_RE.match(raw_version) else DEFAULT_GRAPH_VERSION

    return Settings(
        api_key=os.getenv("API_KEY", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        media_dir=BASE_DIR / "tmp_media",
        media_ttl_seconds=ttl,
        verification_file=BASE_DIR / "tiktokoeZWaUoR6JZiWZHG1YvXt5LMaJvS0ul3.txt",
        tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", "").strip(),
        tiktok_client_key=os.getenv("TIKTOK_CLIENT_KEY", "").strip(),
        tiktok_client_secret=os.getenv("TIKTOK_CLIENT_SECRET", "").strip(),
        tiktok_redirect_uri=os.getenv("TIKTOK_REDIRECT_URI", "").strip(),
        fb_system_user_token=os.getenv("FB_SYSTEM_USER_TOKEN", "").strip(),
        fb_page_id=os.getenv("FB_PAGE_ID", "").strip(),
        fb_graph_version=graph_version,
    )
