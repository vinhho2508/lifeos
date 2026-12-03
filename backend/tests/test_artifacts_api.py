"""/artifacts routes: create, upload, versions, restore, rename and delete.

Per-user scoping is tested on artifact_service: auth only admits ALLOWED_USER_EMAIL,
so a second user can't reach these routes at all.
"""

import pytest

from src.core.database import settings


async def _create(client, headers, **body):
    payload = {"title": "Report", "type": "markdown", "content": "# Report"} | body
    response = await client.post("/artifacts", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_requires_auth(client):
    assert (await client.get("/artifacts")).status_code == 401


async def test_create_list_and_read(client, auth_headers):
    created = await _create(client, auth_headers, description="weekly numbers")

    assert created["current_version"] == 1
    assert created["source"] == "manual"
    assert [v["version"] for v in created["versions"]] == [1]

    listed = (await client.get("/artifacts", headers=auth_headers)).json()
    assert [a["id"] for a in listed] == [created["id"]]
    assert "content" not in listed[0]

    content = (await client.get(f"/artifacts/{created['id']}/content", headers=auth_headers)).json()
    assert content == {
        "id": created["id"],
        "version": 1,
        "type": "markdown",
        "content": "# Report",
    }


async def test_search_query(client, auth_headers):
    await _create(client, auth_headers, title="Budget 2027")
    await _create(client, auth_headers, title="Trip plan")
    listed = (await client.get("/artifacts?query=budget", headers=auth_headers)).json()
    assert [a["title"] for a in listed] == ["Budget 2027"]


async def test_versions_restore_and_rename(client, auth_headers):
    created = await _create(client, auth_headers)
    base = f"/artifacts/{created['id']}"

    edited = await client.post(f"{base}/versions", json={"content": "# v2"}, headers=auth_headers)
    assert edited.status_code == 201
    assert edited.json()["current_version"] == 2
    assert edited.json()["versions"][0]["note"] == "Edited by hand"

    old = (await client.get(f"{base}/content?version=1", headers=auth_headers)).json()
    assert old["content"] == "# Report"

    restored = await client.post(f"{base}/restore", json={"version": 1}, headers=auth_headers)
    assert restored.json()["current_version"] == 3
    current = (await client.get(f"{base}/content", headers=auth_headers)).json()
    assert current["content"] == "# Report"

    renamed = await client.patch(base, json={"title": "Final report"}, headers=auth_headers)
    assert renamed.json()["title"] == "Final report"

    missing = await client.get(f"{base}/content?version=9", headers=auth_headers)
    assert missing.status_code == 404


async def test_new_version_can_switch_format(client, auth_headers):
    created = await _create(client, auth_headers)
    base = f"/artifacts/{created['id']}"

    switched = await client.post(
        f"{base}/versions",
        json={"content": "<h1>Report</h1>", "type": "html"},
        headers=auth_headers,
    )
    assert switched.status_code == 201
    body = switched.json()
    assert body["type"] == "html"
    assert {v["version"]: v["type"] for v in body["versions"]} == {1: "markdown", 2: "html"}

    old = (await client.get(f"{base}/content?version=1", headers=auth_headers)).json()
    new = (await client.get(f"{base}/content", headers=auth_headers)).json()
    assert old["type"] == "markdown"
    assert new["type"] == "html"


async def test_upload_detects_type_from_extension(client, auth_headers):
    files = {"file": ("page.html", b"<h1>Hi</h1>", "text/html")}
    response = await client.post("/artifacts/upload", files=files, headers=auth_headers)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["title"], body["type"]) == ("page", "html")


async def test_upload_explicit_type_and_title(client, auth_headers):
    files = {"file": ("notes.txt", b"plain *text*", "text/plain")}
    data = {"type": "markdown", "title": "My notes"}
    response = await client.post("/artifacts/upload", files=files, data=data, headers=auth_headers)
    assert (response.json()["title"], response.json()["type"]) == ("My notes", "markdown")


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("script.js", b"alert(1)", 415),
        ("latin.md", "caf\xe9".encode("latin-1"), 415),
        ("empty.md", b"   ", 400),
    ],
)
async def test_upload_rejects_bad_files(client, auth_headers, name, data, status):
    files = {"file": (name, data, "application/octet-stream")}
    response = await client.post("/artifacts/upload", files=files, headers=auth_headers)
    assert response.status_code == status


async def test_upload_too_large(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ARTIFACT_MAX_KB", 1)
    files = {"file": ("big.md", b"x" * 2048, "text/markdown")}
    response = await client.post("/artifacts/upload", files=files, headers=auth_headers)
    assert response.status_code == 413


async def test_delete(client, auth_headers):
    created = await _create(client, auth_headers)
    base = f"/artifacts/{created['id']}"
    assert (await client.delete(base, headers=auth_headers)).status_code == 204
    assert (await client.get(base, headers=auth_headers)).status_code == 404
