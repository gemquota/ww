from __future__ import annotations

import asyncio
import os
import unittest
from contextlib import asynccontextmanager
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from src.dashboard.session_store import SessionCapacityError
from pydantic import ValidationError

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


class _FailingSessionStore:
    def __init__(self, error):
        self.error = error

    @asynccontextmanager
    async def acquire(self, session_name, create_client):
        raise self.error
        yield  # pragma: no cover


class _FakeSessionStore:
    async def close_all(self):
        return None

    def __init__(self):
        self.session_name = None
        self.conversation = _FakeConversation()

    @asynccontextmanager
    async def acquire(self, session_name, create_client):
        self.session_name = session_name
        yield self.conversation


class GeminiReviewEndpointTests(unittest.TestCase):
    def test_uses_dedicated_session_and_direct_web_chat(self):
        store = _FakeSessionStore()
        request = dashboard_module.GeminiReviewRequest(
            prompt="Review this change for correctness and security.",
            session_name="muse-pr-review",
            conversation_id="gemini-chat-123",
        )

        with patch.object(dashboard_module, "_browser_sessions", store):
            result = asyncio.run(dashboard_module.gemini_review(request))

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.provider, "gemini-web-session")
        self.assertEqual(result.response, "independent Gemini review")
        self.assertEqual(result.conversation_id, "gemini-chat-123")
        self.assertEqual(store.session_name, "muse-review:muse-pr-review")
        self.assertIsNone(store.conversation.client.resumed)
        self.assertEqual(store.conversation.client.prompts, [request.prompt])

    def test_rejects_blank_prompt(self):
        request = dashboard_module.GeminiReviewRequest.model_construct(
            prompt="   ",
            session_name="muse-review",
            conversation_id=None,
        )
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(dashboard_module.gemini_review(request))
        self.assertEqual(caught.exception.detail, "Empty review prompt")

    def test_rejects_conversation_id_from_another_session(self):
        store = _FakeSessionStore()
        request = dashboard_module.GeminiReviewRequest(
            prompt="Review this change.",
            session_name="muse-pr-review",
            conversation_id="some-other-chat",
        )
        with patch.object(dashboard_module, "_browser_sessions", store):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(dashboard_module.gemini_review(request))
        self.assertEqual(caught.exception.status_code, 409)

    def test_session_name_is_constrained(self):
        for invalid in ("", "space name", "../other-session", "session?x=1"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValidationError):
                    dashboard_module.GeminiReviewRequest(
                        prompt="Review this change.",
                        session_name=invalid,
                    )

    def test_maps_session_capacity_to_503(self):
        request = dashboard_module.GeminiReviewRequest(
            prompt="Review this change.",
            session_name="muse-review",
        )
        store = _FailingSessionStore(SessionCapacityError("review session capacity reached"))
        with patch.object(dashboard_module, "_browser_sessions", store):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(dashboard_module.gemini_review(request))
        self.assertEqual(caught.exception.status_code, 503)

    def test_does_not_leak_provider_exception_details(self):
        request = dashboard_module.GeminiReviewRequest(
            prompt="Review this change.",
            session_name="muse-review",
        )
        store = _FailingSessionStore(RuntimeError("private cookie or prompt detail"))
        with patch.object(dashboard_module, "_browser_sessions", store):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(dashboard_module.gemini_review(request))
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(caught.exception.detail, "Gemini review failed: RuntimeError")
        self.assertNotIn("private cookie", caught.exception.detail)

    def test_rejects_oversized_prompt(self):
        with self.assertRaises(ValidationError):
            dashboard_module.GeminiReviewRequest(
                prompt="x" * 20001,
                session_name="muse-review",
            )


    def test_http_route_requires_configured_api_key(self):
        with patch.dict(os.environ, {"WW_DASHBOARD_API_KEY": "test-secret"}, clear=False):
            with patch.dict(os.environ, {"WW_DASHBOARD_API_KEYS": ""}, clear=False):
                with TestClient(dashboard_module.app) as client:
                    missing = client.post(
                        "/api/v1/providers/gemini/review",
                        json={"prompt": "Review this."},
                    )
                    invalid = client.post(
                        "/api/v1/providers/gemini/review",
                        json={"prompt": "Review this."},
                        headers={"X-API-Key": "wrong-secret"},
                    )
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(invalid.status_code, 401)

    def test_http_route_fails_closed_when_api_key_is_not_configured(self):
        with patch.dict(os.environ, {"WW_DASHBOARD_API_KEY": "", "WW_DASHBOARD_API_KEYS": ""}, clear=False):
            with TestClient(dashboard_module.app) as client:
                response = client.post(
                    "/api/v1/providers/gemini/review",
                    json={"prompt": "Review this."},
                )
        self.assertEqual(response.status_code, 503)


    def test_authenticated_http_route_returns_model_only_review(self):
        store = _FakeSessionStore()
        with patch.dict(os.environ, {"WW_DASHBOARD_API_KEY": "test-secret", "WW_DASHBOARD_API_KEYS": ""}, clear=False):
            with patch.object(dashboard_module, "_browser_sessions", store):
                with TestClient(dashboard_module.app) as client:
                    response = client.post(
                        "/api/v1/providers/gemini/review",
                        json={"prompt": "Review this.", "session_name": "muse-review"},
                        headers={"X-API-Key": "test-secret"},
                    )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["provider"], "gemini-web-session")
        self.assertEqual(payload["response"], "independent Gemini review")
        self.assertEqual(payload["session_name"], "muse-review:muse-review")
        self.assertNotIn("api_key", payload)


if __name__ == "__main__":
    unittest.main()
