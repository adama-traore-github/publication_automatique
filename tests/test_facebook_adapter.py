"""Tests unitaires de FacebookPageAdapter avec httpx.MockTransport (zéro réseau)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.facebook_adapter import FacebookPageAdapter, PageTokenCache
from app.core.exceptions import MediaValidationError


def _json_response(payload: dict, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, json=payload)


@pytest.mark.asyncio
async def test_page_token_cache_avoids_repeated_accounts_calls() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/me/accounts"):
            return _json_response(
                {"data": [{"id": "1486796444509998", "access_token": "page-tok-1"}]}
            )
        if request.url.path.endswith("/1486796444509998/video_reels"):
            return _json_response(
                {"data": [{"id": "1729830588559011", "views": 120, "length": 30.5}]}
            )
        return _json_response({"error": {"code": 404, "message": "not found"}}, 404)

    cache = PageTokenCache(ttl_seconds=300)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = FacebookPageAdapter(
            http_client=client,
            system_user_token="sys-tok-secret",
            default_page_id="1486796444509998",
            token_cache=cache,
        )
        r1 = await adapter.list_reels(limit=5)
        r2 = await adapter.list_reels(limit=5)

    assert len(r1) == 1 and r1[0].id == "1729830588559011"
    assert len(r2) == 1
    assert sum(1 for p in calls if p.endswith("/me/accounts")) == 1


@pytest.mark.asyncio
async def test_token_cache_invalidated_on_meta_190_error() -> None:
    cache = PageTokenCache(ttl_seconds=300)
    await cache.set("sys-tok", "1486796444509998", "stale-tok")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/video_reels"):
            return _json_response(
                {"error": {"code": 190, "message": "Invalid OAuth token"}}, 401
            )
        return _json_response({"data": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = FacebookPageAdapter(
            http_client=client,
            system_user_token="sys-tok",
            default_page_id="1486796444509998",
            token_cache=cache,
        )
        with pytest.raises(Exception):
            await adapter.list_reels()

    assert await cache.get("sys-tok", "1486796444509998") is None


@pytest.mark.asyncio
async def test_page_insights_falls_back_per_metric_on_code_100() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/me/accounts"):
            return _json_response(
                {"data": [{"id": "1486796444509998", "access_token": "ptok"}]}
            )
        if path.endswith("/1486796444509998/insights"):
            metric = request.url.params.get("metric", "")
            if "," in metric or metric == "page_views_total":
                return _json_response(
                    {"error": {"code": 100, "message": "invalid insights metric"}}, 400
                )
            return _json_response(
                {
                    "data": [
                        {
                            "name": metric,
                            "values": [{"end_time": "2026-12-28T08:00:00+0000", "value": 42}],
                        }
                    ]
                }
            )
        return _json_response(
            {
                "id": "1486796444509998",
                "name": "Dem's",
                "followers_count": 820,
                "fan_count": 820,
                "talking_about_count": 180,
            }
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = FacebookPageAdapter(
            http_client=client,
            system_user_token="sys-tok",
            default_page_id="1486796444509998",
        )
        res = await adapter.get_page_insights(days=3)

    assert res.read_insights_available is True
    assert res.unavailable_metrics == ["page_views_total"]
    assert "page_media_view" in res.insights
    assert "page_views_total" not in res.insights


@pytest.mark.asyncio
async def test_check_token_does_not_expose_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/me/permissions"):
            return _json_response(
                {
                    "data": [
                        {"permission": "read_insights", "status": "granted"},
                        {"permission": "pages_show_list", "status": "granted"},
                        {"permission": "ads_read", "status": "declined"},
                    ]
                }
            )
        return _json_response(
            {
                "data": [
                    {
                        "id": "1486796444509998",
                        "name": "Dem's",
                        "tasks": ["MANAGE"],
                        "access_token": "should-never-leak",
                    }
                ]
            }
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = FacebookPageAdapter(
            http_client=client,
            system_user_token="super-secret",
            default_page_id="1486796444509998",
        )
        diag = await adapter.check_token()

    dumped = json.dumps(diag.model_dump())
    assert diag.valid is True
    assert diag.read_insights_granted is True
    assert diag.granted_permissions == ["pages_show_list", "read_insights"]
    assert "super-secret" not in dumped
    assert "should-never-leak" not in dumped


@pytest.mark.asyncio
async def test_insights_and_reels_input_validation() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: _json_response({}))
    ) as client:
        adapter = FacebookPageAdapter(
            http_client=client,
            system_user_token="sys-tok",
            default_page_id="1486796444509998",
        )
        with pytest.raises(MediaValidationError):
            await adapter.get_page_insights(days=0)
        with pytest.raises(MediaValidationError):
            await adapter.get_page_insights(days=91)
        with pytest.raises(MediaValidationError):
            await adapter.list_reels(limit=101)
        with pytest.raises(MediaValidationError):
            await adapter.get_reel_insights("invalid/id")
