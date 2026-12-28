"""Vérifie le câblage FastAPI et la présence des routes publiques/protégées."""

from __future__ import annotations

from app.main import app


def test_expected_routes_registered() -> None:
    paths = set(app.openapi()["paths"].keys())
    expected = {
        "/health",
        "/facebook/pages",
        "/facebook/token-check",
        "/facebook/insights",
        "/facebook/reels",
        "/facebook/reels/{video_id}/insights",
        "/facebook/publish/story/video",
        "/facebook/publish/reel",
        "/facebook/jobs/{job_id}",
    }
    assert expected.issubset(paths)
