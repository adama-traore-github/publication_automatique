"""Tests de validation des modèles Pydantic et des limites TikTok/Facebook."""

from __future__ import annotations

import time

import pytest
from pydantic import ValidationError

from app.models import (
    FacebookTextRequest,
    PublishVideoRequest,
    WebhookPayload,
    utf16_len,
    validate_fb_schedule_time,
)


def test_utf16_len_counts_emojis_as_two_units() -> None:
    assert utf16_len("ab") == 2
    assert utf16_len("🔥") == 2


def test_publish_video_rejects_description_over_utf16_limit() -> None:
    with pytest.raises(ValidationError):
        PublishVideoRequest(
            video_url="https://example.com/v.mp4",
            description="🔥" * 1101,  # 2202 unités UTF-16 > 2200
        )


def test_webhook_normalizes_french_aliases() -> None:
    payload = WebhookPayload(
        content_type="Carrousel",
        images=["https://example.com/1.jpg"],
    )
    assert payload.content_type == "carousel"


def test_webhook_rejects_mixed_video_and_images() -> None:
    with pytest.raises(ValidationError):
        WebhookPayload(
            content_type="video",
            video_url="https://example.com/v.mp4",
            images=["https://example.com/1.jpg"],
        )


def test_validate_fb_schedule_time_bounds() -> None:
    now = int(time.time())
    assert validate_fb_schedule_time(now + 3600) == now + 3600
    with pytest.raises(ValueError):
        validate_fb_schedule_time(now + 60)
    with pytest.raises(ValueError):
        validate_fb_schedule_time(now + 31 * 86400)


def test_facebook_text_request_validates_page_id_pattern() -> None:
    with pytest.raises(ValidationError):
        FacebookTextRequest(message="Salut", page_id="../bad")
