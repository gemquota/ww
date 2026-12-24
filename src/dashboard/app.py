"""WW local API for the shared terminal and browser conversation runtime."""
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.cookie_loader import extract_gemini_cookies, load_cookie_environment
from src.conversation_runtime import ConversationRuntime
from src.dashboard.db import get_db_path, get_memory_db_path
from src.dashboard.routes_auth import dispatch_request, verify_api_key
from src.dashboard.session_store import BrowserSessionStore, SessionCapacityError
from src.tools.workspace import set_workspace_root
from src.ww_client import WWClient
from src.ui_controller import decide as decide_controller, record_feedback as record_ui_feedback
from src.ui_deliberation import deliberate_ui_action
from src.ui_decision import (
    JevConfigurationError,
    JevRequestError,
    decide_ui_action,
    jev_enabled,
)


load_dotenv()

app = FastAPI(
    title="WW Local API",
    version="0.3.0",
    description="Local WW conversation and tool execution API",
)

# Browser access is limited to explicitly trusted origins. Override with a
# comma-separated WW_CORS_ORIGINS environment variable for a custom frontend.
_default_cors_origins = "https://gemquota.github.io"
_cors_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("WW_CORS_ORIGINS", _default_cors_origins).split(",")
    if origin.strip()
]
if "*" in _cors_origins:
    raise RuntimeError("WW_CORS_ORIGINS must list explicit origins; wildcard CORS is unsafe.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
)

WORKSPACE_ROOT = Path(os.getenv("WW_WORKSPACE", os.getcwd())).expanduser().resolve()
set_workspace_root(WORKSPACE_ROOT)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    session_name: str = Field(default="api_default", max_length=128)
    conversation_id: Optional[str] = Field(default=None, max_length=256)


class ChatResponse(BaseModel):
    status: str
    response: str
    session_name: str
    conversation_id: Optional[str] = None


class GeminiReviewRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20000)
    session_name: str = Field(default="muse-review", min_length=1, max_length=96, pattern=r"^[A-Za-z0-9._:-]+$")
    conversation_id: Optional[str] = Field(default=None, max_length=256)


class GeminiReviewResponse(BaseModel):
    status: str
    provider: str
    response: str
    session_name: str
    conversation_id: Optional[str] = None


class UIActionCandidate(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=500)
    risk: str = Field(default="medium", pattern="^(low|medium|high)$")


class UIDecisionRequest(BaseModel):
    objective: str = Field(min_length=1, max_length=1000)
    observation: dict = Field(default_factory=dict)
    candidates: list[UIActionCandidate] = Field(min_length=1, max_length=16)


class UIControllerFeedback(BaseModel):
    objective: str = Field(min_length=1, max_length=1000)
    observation: dict = Field(default_factory=dict)
    action_id: str = Field(min_length=1, max_length=64)
    outcome: str = Field(pattern="^(success|failure|uncertain)$")
    note: str = Field(default="", max_length=500)


# API Versioning & Rate Limiting
@app.middleware("http")
async def api_versioning_and_rate_limit(request, call_next):
    return await dispatch_request(request, call_next)
@app.get("/memory/graph/{session_id}", dependencies=[Security(verify_api_key)])
async def get_memory_graph(session_id: int):
    """Get the Persistent Cognitive Graph (PCG) for a session."""
    db_path = get_memory_db_path()
    if not db_path.exists():
        raise HTTPException(status_code=404, detail="No memory database found")
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        
        # Get nodes
        cursor = conn.execute(
            "SELECT id, event_id, label FROM graph_nodes WHERE session_id = ?",
            (session_id,)
        )
        nodes = [dict(row) for row in cursor.fetchall()]
        
        # Get edges
        cursor = conn.execute(
            "SELECT source_id, target_id, type FROM graph_edges WHERE session_id = ?",
            (session_id,)
        )
        edges = [dict(row) for row in cursor.fetchall()]
        
        # Get scratchpad summary for context
        cursor = conn.execute(
            "SELECT key, value FROM scratchpad WHERE session_id = ?",
            (session_id,)
        )
        scratchpad = {row["key"]: row["value"] for row in cursor.fetchall()}
        
        conn.close()
        return {
            "session_id": session_id,
            "nodes": nodes,
            "edges": edges,
            "scratchpad": scratchpad
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/health", dependencies=[Security(verify_api_key)])
async def health():
    """Authenticated local backend health check."""
    db_exists = get_db_path().exists()
    return {
        "status": "ok",
        "version": "0.3.0",
        "database": "connected" if db_exists else "no sessions yet"
    }


_browser_sessions = BrowserSessionStore(max_sessions=64, idle_ttl=1800)


class BrowserConversation:
    """One browser session backed by the same client and runtime as the terminal."""

    def __init__(self, client: WWClient, runtime: ConversationRuntime):
        self.client = client
        self.runtime = runtime

    async def close(self) -> None:
        await self.client.close()


async def _create_browser_client(session_id: str) -> BrowserConversation:
    # Match the terminal's authentication path, including the optional
    # SECURE_1PSIDTS cookie and Netscape cookies.txt fallback.
    if not os.getenv("SECURE_1PSID"):
        cookie_file = Path(os.getenv("WW_COOKIE_FILE", "cookies.txt")).expanduser()
        if cookie_file.is_file():
            try:
                load_cookie_environment(cookie_file)
            except ValueError as exc:
                raise HTTPException(status_code=503, detail=f"Invalid Gemini cookie file: {exc}") from exc

    client = WWClient()
    try:
        await client.connect()
    except Exception as exc:
        detail = "Gemini Web Chat is unavailable. Check SECURE_1PSID and WW_COOKIE_FILE."
        if "Google redirected the Gemini session to its sign-in page" in str(exc):
            detail = (
                "Google redirected the Gemini session to its sign-in page. "
                "Refresh cookies.txt from a browser currently signed in to "
                "gemini.google.com, then retry."
            )
        raise HTTPException(status_code=503, detail=detail) from exc
    runtime = ConversationRuntime(client, workspace_root=WORKSPACE_ROOT, session_id=session_id)
    return BrowserConversation(client, runtime)


@app.on_event("shutdown")
async def close_browser_sessions() -> None:
    await _browser_sessions.close_all()


@app.get("/api/v1/runtime", dependencies=[Security(verify_api_key)])
async def runtime_status():
    """Describe the active local backend without exposing credentials or full paths."""
    credentials_ready = bool(os.getenv("SECURE_1PSID"))
    if not credentials_ready:
        try:
            cookie_path = Path(os.getenv("WW_COOKIE_FILE", "cookies.txt")).expanduser()
            credentials_ready = bool(extract_gemini_cookies(cookie_path).get("SECURE_1PSID"))
        except (OSError, ValueError):
            credentials_ready = False
    return {
        "status": "ok",
        "workspace": WORKSPACE_ROOT.name,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "execution_backend": "current-process",
        "gemini_credentials_configured": credentials_ready,
        "features": ["conversation-runtime", "tool-feedback", "local-approval", "sse-streaming", "gemini-web-review"] + (["jev-ui-decisions"] if jev_enabled() else []),
    }


@app.post(
    "/api/v1/providers/gemini/review",
    response_model=GeminiReviewResponse,
    dependencies=[Security(verify_api_key)],
)
async def gemini_review(request: GeminiReviewRequest):
    """Call the authenticated Gemini Web session without entering WW's local tool loop.

    This is a model-only review surface: it does not expose workspace tools,
    shell execution, RAB device actions or local approval controls.
    """
    if not request.prompt.strip():
        raise HTTPException(status_code=400, detail="Empty review prompt")
    # Keep provider-review conversations separate from ordinary browser chats.
    session_name = f"muse-review:{request.session_name}"
    try:
        async with _browser_sessions.acquire(
            session_name, lambda: _create_browser_client(session_name)
        ) as conversation:
            if request.conversation_id and request.conversation_id != conversation.client.active_chat_id:
                raise HTTPException(
                    status_code=409,
                    detail="Conversation ID does not belong to this active review session.",
                )
            output = await conversation.client.ask_output(request.prompt)
            response_text = getattr(output, "text", None) or str(output)
            return GeminiReviewResponse(
                status="ok",
                provider="gemini-web-session",
                response=response_text,
                session_name=session_name,
                conversation_id=conversation.client.active_chat_id,
            )
    except SessionCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini review failed: {type(exc).__name__}") from exc


@app.post("/api/v1/ui/decide", dependencies=[Security(verify_api_key)])
async def decide_ui(request: UIDecisionRequest):
    """Return a Jev-backed UI action suggestion; never execute it."""
    if not jev_enabled():
        raise HTTPException(status_code=503, detail="Jev is not configured on this backend.")
    try:
        return await decide_ui_action(
            objective=request.objective,
            observation=request.observation,
            candidates=[candidate.model_dump() for candidate in request.candidates],
        )
    except JevConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except JevRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/v1/ui/controller/decide", dependencies=[Security(verify_api_key)])
async def decide_ui_controller(request: UIDecisionRequest):
    """Route a UI choice to fast Jev or explicitly request deliberation."""
    try:
        candidates = [candidate.model_dump() for candidate in request.candidates]
        async def system2(objective, observation, candidates, experience):
            return await deliberate_ui_action(objective, observation, candidates, experience)
        return await decide_controller(
            objective=request.objective,
            observation=request.observation,
            candidates=candidates,
            system2=system2,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/ui/controller/feedback", dependencies=[Security(verify_api_key)])
async def ui_controller_feedback(request: UIControllerFeedback):
    """Persist outcome feedback for the local UI decision policy."""
    try:
        return record_ui_feedback(
            objective=request.objective,
            observation=request.observation,
            action_id=request.action_id,
            outcome=request.outcome,
            note=request.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/chat", response_model=ChatResponse, dependencies=[Security(verify_api_key)])
async def chat(request: ChatRequest):
    """Stateful browser chat through the shared terminal/browser conversation runtime."""
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Empty message")
    session_name = request.session_name.strip()[:128] or "api_default"
    try:
        async with _browser_sessions.acquire(
            session_name, lambda: _create_browser_client(session_name)
        ) as conversation:
            if request.conversation_id and request.conversation_id != conversation.client.active_chat_id:
                await conversation.client.resume_conversation(request.conversation_id)
                conversation.runtime.conversation_changed()
            output = await conversation.runtime.ask_output(request.message)
            response_text = getattr(output, "text", None) or str(output)
            return ChatResponse(
                status="ok",
                response=response_text,
                session_name=session_name,
                conversation_id=conversation.client.active_chat_id,
            )
    except SessionCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"WW conversation failed: {type(exc).__name__}") from exc


@app.post("/api/v1/chat/stream", dependencies=[Security(verify_api_key)])
async def chat_stream(request: ChatRequest):
    """Stream visible model text and tool lifecycle events as server-sent events."""
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Empty message")
    session_name = request.session_name.strip()[:128] or "api_default"

    async def events():
        from src.rab_status import RABTaskPublisher
        publisher = RABTaskPublisher(session_name, request.message)
        await publisher.begin()
        try:
            async with _browser_sessions.acquire(
                session_name, lambda: _create_browser_client(session_name)
            ) as conversation:
                if request.conversation_id and request.conversation_id != conversation.client.active_chat_id:
                    await conversation.client.resume_conversation(request.conversation_id)
                    conversation.runtime.conversation_changed()
                yield "data: " + json.dumps({
                    "type": "connected",
                    "conversation_id": conversation.client.active_chat_id,
                    "session_name": session_name,
                }) + "\n\n"
                async for event in conversation.runtime.stream(request.message):
                    await publisher.handle(event)
                    if event.get("type") == "done":
                        event["conversation_id"] = conversation.client.active_chat_id
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except Exception as exc:
            failure = {"type": "error", "message": f"WW conversation failed: {type(exc).__name__}"}
            await publisher.handle(failure)
            yield "data: " + json.dumps(failure) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/sessions", dependencies=[Security(verify_api_key)])
async def list_sessions(skip: int = 0, limit: int = 20):
    """List recent sessions from telemetry database."""
    db_path = get_db_path()
    if not db_path.exists():
        return {"sessions": [], "total": 0}
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(
            "SELECT id, start_timestamp, end_timestamp, summary FROM sessions ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, skip)
        )
        sessions = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return {"sessions": sessions, "total": len(sessions)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/session/{session_id}", dependencies=[Security(verify_api_key)])
async def get_session(session_id: int):
    """Get full interaction history for a session."""
    db_path = get_db_path()
    if not db_path.exists():
        raise HTTPException(status_code=404, detail="No database found")
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        session = cursor.fetchone()
        if not session:
            conn.close()
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
        cursor = conn.execute(
            "SELECT timestamp, role, content, type FROM interactions WHERE session_id = ? ORDER BY timestamp ASC",
            (session_id,)
        )
        interactions = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return {"session": dict(session), "interactions": interactions, "total_interactions": len(interactions)}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/stats", dependencies=[Security(verify_api_key)])
async def stats():
    """Aggregated telemetry statistics: event timeline, tool usage counts."""
    db_path = get_db_path()
    if not db_path.exists():
        return {"error": "No telemetry database found"}
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        
        # Total counts
        session_count = conn.execute("SELECT COUNT(*) as c FROM sessions").fetchone()["c"]
        interaction_count = conn.execute("SELECT COUNT(*) as c FROM interactions").fetchone()["c"]
        
        # Tool usage (content containing 'tool:' patterns)
        tool_cursor = conn.execute(
            "SELECT content FROM interactions WHERE content LIKE '%tool:%' OR type = 'tool_output'"
        )
        tool_types = {"read": 0, "write": 0, "shell": 0, "search": 0, "replace": 0, "delegate": 0, "other": 0}
        for row in tool_cursor:
            text = row["content"].lower()
            for t in list(tool_types.keys()):
                if f"tool:{t}" in text or f"({t.upper()})" in text:
                    tool_types[t] = tool_types.get(t, 0) + 1
        
        # Interactions by type
        type_cursor = conn.execute("SELECT type, COUNT(*) as c FROM interactions GROUP BY type")
        by_type = {row["type"]: row["c"] for row in type_cursor.fetchall()}
        
        conn.close()
        return {
            "sessions": session_count,
            "total_interactions": interaction_count,
            "tool_usage": tool_types,
            "interactions_by_type": by_type
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class ToolExecuteRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=64)
    args: dict = Field(default_factory=dict, max_length=64)
    session_name: str = Field(default="api_default", max_length=128)


@app.post("/tools/execute", dependencies=[Security(verify_api_key)])
async def execute_tool(request: ToolExecuteRequest):
    """Execute an opt-in read-only tool through the shared conversation runtime."""
    # Direct browser tool requests remain read-only and opt-in. Model-generated
    # privileged operations use the shared runtime and require terminal approval.
    if os.getenv("WW_REMOTE_TOOLS_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        raise HTTPException(
            status_code=403,
            detail="Remote tools are disabled. Set WW_REMOTE_TOOLS_ENABLED=1 to enable read-only tools.",
        )
    from src.tools.tool_policy import remote_tool_allowed

    if not remote_tool_allowed(request.tool):
        raise HTTPException(
            status_code=403,
            detail=f"Remote tool '{request.tool}' is not exposed by the read-only browser API.",
        )

    session_name = request.session_name.strip()[:128] or "api_default"
    try:
        async with _browser_sessions.acquire(
            session_name, lambda: _create_browser_client(session_name)
        ) as conversation:
            result = await conversation.runtime.execute_tool(request.tool, request.args)
            return {"status": "ok", **result}
    except SessionCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Tool execution failed: {type(exc).__name__}") from exc


@app.get("/api/v1/stats/metering", dependencies=[Security(verify_api_key)])
async def usage_metering():
    """Usage metering: requests/min, active sessions, error rate, latency percentiles.
    Addresses NEW-F1#3 (Naomi Chen)."""
    db_path = get_db_path()
    if not db_path.exists():
        return {"error": "No telemetry database found"}
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        
        import time as _time2
        now = _time2.time()
        window_5min = now - 300
        
        # Requests in last 5 min
        recent = conn.execute(
            "SELECT COUNT(*) as c FROM interactions WHERE timestamp >= ?",
            (window_5min,)
        ).fetchone()["c"]
        
        # Active sessions (with activity in last 5 min)
        active = conn.execute(
            "SELECT COUNT(DISTINCT session_id) as c FROM interactions WHERE timestamp >= ?",
            (window_5min,)
        ).fetchone()["c"]
        
        # Error rate
        total_ops = conn.execute("SELECT COUNT(*) as c FROM interactions").fetchone()["c"]
        errors = conn.execute(
            "SELECT COUNT(*) as c FROM interactions WHERE content LIKE '%error%' OR content LIKE '%fail%' OR content LIKE '%exception%'"
        ).fetchone()["c"]
        error_rate = round(errors / max(total_ops, 1) * 100, 2) if total_ops > 0 else 0.0
        
        total_sessions = conn.execute("SELECT COUNT(*) as c FROM sessions").fetchone()["c"] if db_path.exists() else 0
        conn.close()
        return {
            "requests_per_min": round(recent / 5, 1),
            "active_sessions_5min": active,
            "total_sessions": total_sessions,
            "error_rate_percent": error_rate,
            "total_operations": total_ops,
            "timestamp": now,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/chat-ui", include_in_schema=False)
async def chat_ui():
    """Serve the lightweight browser chat client."""
    return FileResponse(Path(__file__).with_name("chat.html"), media_type="text/html")


@app.get("/")
async def root():
    """Dashboard index with API documentation."""
    return {
        "name": "WW Local API",
        "version": "0.3.0",
        "endpoints": {
            "GET  /api/v1/health": "Authenticated backend health",
            "GET  /api/v1/runtime": "Workspace and runtime readiness",
            "POST /api/v1/chat/stream": "Streaming chat and tool events",
            "POST /chat": "Non-streaming compatibility chat",
            "POST /tools/execute": "Opt-in read-only tool execution",
            "GET  /chat-ui": "Serve the browser workspace",
            "GET  /sessions": "List recent telemetry sessions",
            "GET  /docs": "OpenAPI documentation (Swagger UI)"
        }
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host=os.getenv("WW_DASHBOARD_HOST", "127.0.0.1"),
        port=int(os.getenv("WW_DASHBOARD_PORT", "8081")),
        log_level=os.getenv("WW_DASHBOARD_LOG_LEVEL", "info"),
    )
