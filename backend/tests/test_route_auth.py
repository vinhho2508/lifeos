"""Routes the web app calls without a trailing slash must answer directly: a 307 to
/tasks/ points the browser at the backend's own origin, which drops the Authorization
header, so the app got a 401 and logged the user out."""

import pytest


@pytest.mark.parametrize("path", ["/tasks", "/settings"])
async def test_no_slash_redirect_and_login_required(client, path):
    response = await client.get(path)

    assert response.status_code == 401


@pytest.mark.parametrize("path", ["/tasks", "/settings"])
async def test_logged_in_requests_are_answered_directly(client, auth_headers, path):
    response = await client.get(path, headers=auth_headers)

    assert response.status_code == 200


async def test_settings_update_requires_login(client):
    response = await client.put("/settings", json={"timezone": "UTC"})

    assert response.status_code == 401


async def test_settings_update_applies_to_the_logged_in_user(client, auth_headers):
    response = await client.put("/settings", json={"timezone": "UTC"}, headers=auth_headers)

    assert response.status_code == 200
    assert (await client.get("/settings", headers=auth_headers)).json()["settings"][
        "timezone"
    ] == "UTC"
