"""Verify the scaffold's same-origin release smoke contracts."""

from unittest import TestCase

import pytest
from httpx import ASGITransport, AsyncClient

from api.config import Settings
from api.main import create_app

_check = TestCase()


@pytest.mark.asyncio
async def test_health_without_frontend_or_database(tmp_path):
    """Verify liveness without a frontend build or a database.

    Run 4d2511bff8734343aefca8b7f910b4a3 / TASK-003 / AC-003.
    """
    app = create_app(
        Settings(environment="local", database=None),
        frontend_dist=tmp_path / "unbuilt",
    )

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get(
            "/api/health", headers={"Accept": "text/html"}
        )

    _check.assertEqual(response.status_code, 200)
    _check.assertTrue(
        response.headers["content-type"].startswith("application/json")
    )
    _check.assertEqual(response.json(), {"status": "ok"})


@pytest.mark.asyncio
async def test_browser_navigation_preserves_api_boundary(tmp_path):
    """Verify the SPA shell and JSON for an unmatched API navigation.

    Run 4d2511bff8734343aefca8b7f910b4a3 / TASK-003 / AC-003.
    """
    shell = "<!doctype html><html><body>SPA fixture</body></html>"
    (tmp_path / "index.html").write_text(shell, encoding="utf-8")
    app = create_app(
        Settings(environment="local", database=None),
        frontend_dist=tmp_path,
    )

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Accept": "text/html"},
    ) as client:
        root_response = await client.get("/")
        deep_link_response = await client.get("/reports/month")
        api_response = await client.get("/api/v1/release-smoke-missing")

    for response in (root_response, deep_link_response):
        _check.assertEqual(response.status_code, 200)
        _check.assertTrue(
            response.headers["content-type"].startswith("text/html")
        )
        _check.assertEqual(response.text, shell)

    _check.assertEqual(api_response.status_code, 404)
    _check.assertTrue(
        api_response.headers["content-type"].startswith("application/json")
    )
    _check.assertEqual(api_response.json()["code"], "not_found")
