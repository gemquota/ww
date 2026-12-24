from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

dashboard_module = import_module("src.dashboard.app")


class _FakeClient:
    active_chat_id = "gemini-chat-123"

    def __init__(self):
        self.resumed = None
        self.prompts = []

    async def resume_conversation(self, conversation_id: str):
        self.resumed = conversation_id

    async def ask_output(self, prompt: str):
        self.prompts.append(prompt)
        return SimpleNamespace(text="independent Gemini review")


class _FakeConversation:
    def __init__(self):
        self.client = _FakeClient()
        self.runtime = SimpleNamespace(
            ask_output=lambda _prompt: (_ for _ in ()).throw(
                AssertionError("review route must not enter the local tool runtime")
            )
        )


class _FakeSessionStore:
    def __init__(self):
        self.session_name = None
        self.conversation = _FakeConversation()

    @asynccontextmanager
    async def acquire(self, session_name, create_client):
        self.session_name = session_name
        yield self.conversation


def test_gemini_review_uses_dedicated_session_and_direct_web_chat():
    store = _FakeSessionStore()
    request = dashboard_module.GeminiReviewRequest(
        prompt="Review this change for correctness and security.",
        session_name="muse-pr-review",
        conversation_id="gemini-chat-123",
    )

    with patch.object(dashboard_module, "_browser_sessions", store):
        result = asyncio.run(dashboard_module.gemini_review(request))

    assert result.status == "ok"
    assert result.provider == "gemini-web-session"
    assert result.response == "independent Gemini review"
    assert result.conversation_id == "gemini-chat-123"
    assert store.session_name == "muse-review:muse-pr-review"
    assert store.conversation.client.resumed is None
    assert store.conversation.client.prompts == [request.prompt]


def test_gemini_review_rejects_blank_prompt():
    request = dashboard_module.GeminiReviewRequest.model_construct(
        prompt="   ",
        session_name="muse-review",
        conversation_id=None,
    )
    try:
        asyncio.run(dashboard_module.gemini_review(request))
    except Exception as exc:
        assert getattr(exc, "detail", "") == "Empty review prompt"
    else:
        raise AssertionError("blank prompt was accepted")



def test_gemini_review_rejects_conversation_id_from_another_session():
    from fastapi import HTTPException

    store = _FakeSessionStore()
    request = dashboard_module.GeminiReviewRequest(
        prompt="Review this change.",
        session_name="muse-pr-review",
        conversation_id="some-other-chat",
    )
    with patch.object(dashboard_module, "_browser_sessions", store):
        try:
            asyncio.run(dashboard_module.gemini_review(request))
        except HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError("cross-session conversation ID was accepted")

\n\ndef test_gemini_review_session_name_is_constrained():
    from pydantic import ValidationError

    for invalid in ("", "space name", "../other-session", "session?x=1"):
        try:
            dashboard_module.GeminiReviewRequest(
                prompt="Review this change.",
                session_name=invalid,
            )
        except ValidationError:
            continue
        raise AssertionError(f"unsafe session name was accepted: {invalid!r}")


def test_gemini_review_request_rejects_oversized_prompt():
    from pydantic import ValidationError

    try:
        dashboard_module.GeminiReviewRequest(
            prompt="x" * 20001,
            session_name="muse-review",
        )
    except ValidationError:
        return
    raise AssertionError("oversized review prompt was accepted")
