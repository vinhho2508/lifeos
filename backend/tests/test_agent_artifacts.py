"""Agent artifact tools: create/edit/rewrite/list/read, the artifact stream event,
what is stored in the message, and how it is replayed as history."""

import uuid

from langchain_core.messages import AIMessage, ToolMessage

from src.agent.events import TOOL_INPUT_MAX_CHARS
from src.agent.history import assistant_blocks_to_messages
from src.core.database import async_session_factory, settings
from src.models.all_models import ArtifactSourceEnum, ArtifactTypeEnum, Conversation
from src.services import artifact_service
from tests.agent_helpers import assistant_messages, call, run_turn, types, use_script

LONG_HTML = "<!DOCTYPE html><html><body>" + "<p>row</p>" * 500 + "</body></html>"


async def _artifacts(user):
    async with async_session_factory() as db:
        return await artifact_service.list_(db, user.id)


async def _content(user, artifact_id, version=None) -> str:
    async with async_session_factory() as db:
        return (await artifact_service.read(db, user.id, artifact_id, version)).content


async def test_create_artifact_emits_card_and_links_conversation(owner, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_APP_URL", "https://lifeos.test/")
    model = use_script(
        monkeypatch,
        call("create_artifact", "c1", title="Budget", type="markdown", content="# Budget\n\nok"),
        AIMessage(content="Here's your budget."),
    )

    events = await run_turn(owner, "make me a budget doc")

    assert types(events) == ["tool_call", "tool_result", "artifact", "text", "done"]
    [artifact] = await _artifacts(owner)
    card = next(e for e in events if e["type"] == "artifact")
    assert card == {
        "type": "artifact",
        "id": str(artifact.id),
        "version": 1,
        "title": "Budget",
        "artifact_type": "markdown",
        "url": f"https://lifeos.test/artifacts/{artifact.id}?v=1",
        "preview": "# Budget\n\nok",
    }
    assert artifact.source == ArtifactSourceEnum.AGENT
    async with async_session_factory() as db:
        conversation = await db.get(Conversation, artifact.source_conversation_id)
    assert conversation is not None and conversation.user_id == owner.id

    # The model gets the id back, not the content.
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert str(artifact.id) in tool_message.content
    assert "# Budget" not in tool_message.content

    [message] = await assistant_messages(owner)
    assert any(b["type"] == "artifact" and b["id"] == str(artifact.id) for b in message.content)


async def test_html_artifact_has_no_preview(owner, monkeypatch):
    use_script(
        monkeypatch,
        call("create_artifact", "c1", title="Chart", type="html", content="<h1>x</h1>"),
        AIMessage(content="Done."),
    )
    events = await run_turn(owner, "chart please")
    card = next(e for e in events if e["type"] == "artifact")
    assert card["artifact_type"] == "html" and "preview" not in card


async def test_long_tool_input_is_compacted_in_stream_and_storage(owner, monkeypatch):
    use_script(
        monkeypatch,
        call("create_artifact", "c1", title="Page", type="html", content=LONG_HTML),
        AIMessage(content="Done."),
    )

    events = await run_turn(owner, "build a page")

    shown = next(e for e in events if e["type"] == "tool_call")["input"]["content"]
    assert len(shown) < TOOL_INPUT_MAX_CHARS
    assert shown.endswith(f"…[{len(LONG_HTML)} chars]")
    [artifact] = await _artifacts(owner)
    assert await _content(owner, artifact.id) == LONG_HTML  # the tool got the full content
    [message] = await assistant_messages(owner)
    stored = next(b for b in message.content if b["type"] == "tool_call")
    assert stored["input"]["content"] == shown


async def test_edit_and_rewrite_add_versions(owner, monkeypatch):
    async with async_session_factory() as db:
        artifact, _ = await artifact_service.create(
            db,
            owner.id,
            title="Plan",
            type=ArtifactTypeEnum.MARKDOWN,
            content="# Plan\n\ncolor: red",
            source=ArtifactSourceEnum.MANUAL,
        )
    aid = str(artifact.id)
    use_script(
        monkeypatch,
        call("edit_artifact", "c1", artifact_id=aid, old_text="red", new_text="blue"),
        call("rewrite_artifact", "c2", artifact_id=aid, content="# Plan v3", note="shorter"),
        AIMessage(content="Updated."),
    )

    events = await run_turn(owner, "make it blue, then shorten it")

    cards = [e for e in events if e["type"] == "artifact"]
    assert [c["version"] for c in cards] == [2, 3]
    assert cards[0]["preview"] == "# Plan\n\ncolor: blue"
    assert await _content(owner, artifact.id, 2) == "# Plan\n\ncolor: blue"
    assert await _content(owner, artifact.id) == "# Plan v3"


async def test_rewrite_can_convert_markdown_to_html(owner, monkeypatch):
    async with async_session_factory() as db:
        artifact, _ = await artifact_service.create(
            db,
            owner.id,
            title="Plan",
            type=ArtifactTypeEnum.MARKDOWN,
            content="# Plan",
            source=ArtifactSourceEnum.MANUAL,
        )
    html = "<!DOCTYPE html><html><body><h1>Plan</h1></body></html>"
    use_script(
        monkeypatch,
        call("rewrite_artifact", "c1", artifact_id=str(artifact.id), content=html, type="html"),
        AIMessage(content="Converted."),
    )

    events = await run_turn(owner, "make it an html page")

    [card] = [e for e in events if e["type"] == "artifact"]
    assert card["artifact_type"] == "html"
    assert "preview" not in card
    async with async_session_factory() as db:
        found = await artifact_service.read(db, owner.id, artifact.id)
        old = await artifact_service.read(db, owner.id, artifact.id, 1)
    assert found.artifact.type == ArtifactTypeEnum.HTML
    assert found.content == html
    assert artifact_service.version_type(found.version) == ArtifactTypeEnum.HTML
    assert artifact_service.version_type(old.version) == ArtifactTypeEnum.MARKDOWN


async def test_edit_mismatch_is_a_tool_error(owner, monkeypatch):
    async with async_session_factory() as db:
        artifact, _ = await artifact_service.create(
            db,
            owner.id,
            title="Plan",
            type=ArtifactTypeEnum.MARKDOWN,
            content="a a",
            source=ArtifactSourceEnum.MANUAL,
        )
    use_script(
        monkeypatch,
        call("edit_artifact", "c1", artifact_id=str(artifact.id), old_text="a", new_text="b"),
        AIMessage(content="Hmm."),
    )

    events = await run_turn(owner, "change a to b")

    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "error"
    assert "matches 2 places" in result["summary"]
    assert "artifact" not in types(events)


async def test_bad_or_foreign_artifact_id_is_a_tool_error(owner, other_user, monkeypatch):
    async with async_session_factory() as db:
        theirs, _ = await artifact_service.create(
            db,
            other_user.id,
            title="Secret",
            type=ArtifactTypeEnum.MARKDOWN,
            content="secret",
            source=ArtifactSourceEnum.MANUAL,
        )
    use_script(
        monkeypatch,
        call("read_artifact", "c1", artifact_id="not-a-uuid"),
        call("read_artifact", "c2", artifact_id=str(theirs.id)),
        call("read_artifact", "c3", artifact_id=str(uuid.uuid4())),
        AIMessage(content="Not found."),
    )

    events = await run_turn(owner, "read it")

    results = [e for e in events if e["type"] == "tool_result"]
    assert [r["status"] for r in results] == ["error"] * 3
    assert "not a valid id" in results[0]["summary"]
    assert all("secret" not in str(r) for r in results)


async def test_list_and_read(owner, monkeypatch):
    async with async_session_factory() as db:
        artifact, _ = await artifact_service.create(
            db,
            owner.id,
            title="Daily briefing",
            type=ArtifactTypeEnum.MARKDOWN,
            content="# News\n\nall good",
            source=ArtifactSourceEnum.CRON,
            cron_job_name="daily_news_digest",
        )
    model = use_script(
        monkeypatch,
        call("list_artifacts", "c1", query="briefing"),
        call("read_artifact", "c2", artifact_id=str(artifact.id)),
        AIMessage(content="All good."),
    )

    events = await run_turn(owner, "what did the briefing say?")

    listed = next(e for e in events if e["type"] == "tool_result")
    assert listed["output"][0]["title"] == "Daily briefing"
    read_message = [m for m in model.calls[2] if isinstance(m, ToolMessage)][-1]
    assert "all good" in read_message.content
    read_result = [e for e in events if e["type"] == "tool_result"][-1]
    assert "content" not in read_result["output"]  # content is not stored in the message
    assert "artifact" not in types(events)  # reading doesn't open the panel


def test_history_replay_skips_artifact_blocks():
    blocks = [
        {"type": "tool_call", "id": "c1", "name": "create_artifact", "input": {"title": "X"}},
        {
            "type": "tool_result",
            "id": "c1",
            "name": "create_artifact",
            "status": "ok",
            "summary": "Created 'X' (v1)",
            "output": {"id": "abc", "version": 1, "title": "X", "type": "markdown"},
        },
        {"type": "artifact", "id": "abc", "version": 1, "title": "X", "artifact_type": "markdown"},
        {"type": "text", "text": "Done."},
    ]
    messages = assistant_blocks_to_messages(blocks)
    assert [type(m).__name__ for m in messages] == ["AIMessage", "ToolMessage", "AIMessage"]
    assert '"id": "abc"' in messages[1].content


async def test_demo_model_creates_an_artifact(owner):
    # No API keys in tests, so the real build_model returns the demo model.
    events = await run_turn(owner, "make a report about my week")
    assert "artifact" in types(events)
    [artifact] = await _artifacts(owner)
    assert artifact.title == "Demo artifact"
