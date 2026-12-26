"""Chat routes: talk to the AI agent, reload a session, answer a cancellation request."""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from decimal import Decimal
from typing import Optional
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from openai import RateLimitError
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import stream_agent
from app.agent.usage import TurnUsage
from app.api.client_ip import get_client_ip
from app.api.dependencies import get_db
from app.db.database import async_session
from app.services.booking_write_service import Refused, answer_cancellation
from app.services.cancellation_service import get_cancellation
from app.services.conversation_service import (
    add_messages, get_or_create_session, get_visible_messages, load_history,
)
from app.services.limit_service import save_tokens, start_chat_request

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

UNAVAILABLE = "The assistant is temporarily unavailable. Please try again."
BUSY = "The assistant is getting too many questions right now. Please try again in a few minutes."


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="User's message")
    session_id: Optional[UUID] = Field(
        default=None, description="session_id of the previous response; leave out to start a new conversation"
    )


class ChatResponse(BaseModel):
    response: str = Field(..., description="Agent's response text")
    session_id: UUID = Field(..., description="Created by the server; send it with the next message")
    tool_calls_made: list[str] = Field(default_factory=list, description="Tools used in this turn")
    tool_results: list[dict] = Field(default_factory=list, description="Raw tool output data for rich UI rendering")


class VisibleMessage(BaseModel):
    id: int
    role: str
    content: str
    created_at: str
    tool_results: list[dict]


class SessionMessages(BaseModel):
    messages: list[VisibleMessage]


class CancellationAnswer(BaseModel):
    expected_refund: Decimal = Field(..., description="The refund the page showed; refused if it has changed")


class Cancellation(BaseModel):
    status: str = Field(..., description="pending, cancelled, kept or expired")
    flight: dict
    passengers: list[str]
    refund_amount: float
    expires_at: str


# A header, not a URL parameter: whoever has the session ID can read the chat, and URLs end up in logs.
SessionHeader = Header(..., alias="X-Session-ID")


async def _run_turn(
    db: AsyncSession, request: ChatRequest, http_request: Request, request_id: int
) -> AsyncGenerator[dict, None]:
    """One chat turn, for both endpoints. Yields the agent's events; `done` holds a ChatResponse.

    The history lives on the server. The whole turn is committed at the end, just
    before `done`, so a failed or abandoned turn stores nothing but its tokens.
    """
    usage = TurnUsage()
    session_id = request.session_id
    try:
        session_id = await get_or_create_session(db, request.session_id)
        events = stream_agent(
            db=db,
            user_message=request.message,
            history=await load_history(db, session_id),
            session_id=session_id,
            client_ip=get_client_ip(http_request),
            turn_usage=usage,
        )
        async with aclosing(events):
            async for event in events:
                if event["type"] != "done":
                    yield event
                    continue
                await add_messages(db, session_id, event["new_messages"], event["tool_results"])
                await db.commit()
                yield {
                    "type": "done",
                    "response": event["response"],
                    "session_id": str(session_id),
                    "tool_calls_made": event["tool_calls_made"],
                    "tool_results": event["tool_results"],
                }
    except Exception as e:
        http_request.state.log["error"] = type(e).__name__  # the status of a stream is 200 even then
        raise
    finally:
        http_request.state.log.update(usage.log_fields())
        try:
            # Shielded: when the user leaves, everything else that waits here is cancelled.
            with anyio.move_on_after(5, shield=True):
                await save_tokens(request_id, session_id, usage.input_tokens, usage.output_tokens)
        except Exception:
            logger.exception("Saving the tokens failed")  # the turn itself is fine


@router.post("", response_model=ChatResponse)
async def chat(request: ChatRequest, http_request: Request, db: AsyncSession = Depends(get_db)):
    """Main chat endpoint. Sends the user message to the QanotSharq AI agent."""
    request_id = await start_chat_request(get_client_ip(http_request), request.session_id)
    try:
        async with aclosing(_run_turn(db, request, http_request, request_id)) as events:
            async for event in events:
                pass
    except RateLimitError as e:
        logger.warning("Model limit reached: %s", e)
        raise HTTPException(status_code=429, detail=BUSY) from e
    except Exception as e:
        # Log the full error server-side; never echo internal details (DB/model
        # error text, hostnames, keys in URLs) back to the client.
        logger.exception("Chat request failed")
        raise HTTPException(status_code=500, detail=UNAVAILABLE) from e
    return event


def _sse(event: dict) -> str:
    """One server-sent event. json.dumps escapes line breaks, so the data is always one line."""
    data = {key: value for key, value in event.items() if key != "type"}
    return f"event: {event['type']}\ndata: {json.dumps(data)}\n\n"


async def _stream_turn(request: ChatRequest, http_request: Request, request_id: int) -> AsyncGenerator[str, None]:
    try:
        # Its own session: FastAPI closes the one from Depends(get_db) before a stream starts.
        async with async_session() as db, aclosing(_run_turn(db, request, http_request, request_id)) as events:
            async for event in events:
                yield _sse(event)
    except RateLimitError as e:
        logger.warning("Model limit reached: %s", e)
        yield _sse({"type": "error", "detail": BUSY})
    except Exception:
        # The 200 status is already sent, so the error has to be an event.
        logger.exception("Chat stream failed")
        yield _sse({"type": "error", "detail": UNAVAILABLE})


class _ClosingStream(StreamingResponse):
    """Closes the generator at once when the user leaves, which stops the OpenAI request."""

    async def stream_response(self, send) -> None:
        async with aclosing(self.body_iterator):
            await super().stream_response(send)


@router.post("/stream", response_class=StreamingResponse)
async def chat_stream(request: ChatRequest, http_request: Request):
    """The same turn as POST /api/chat, sent as server-sent events while it runs.

    Events: `token`, `tool_start`, `tool_result`, then `done` (a ChatResponse) or `error`.
    """
    # Before the stream, while the status can still be 429.
    request_id = await start_chat_request(get_client_ip(http_request), request.session_id)
    return _ClosingStream(
        _stream_turn(request, http_request, request_id),
        media_type="text/event-stream",
        # Without these a proxy may collect the whole reply first. X-Accel-Buffering is for Nginx.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/messages", response_model=SessionMessages)
async def messages(session_id: UUID = SessionHeader, db: AsyncSession = Depends(get_db)):
    """The visible messages of a session, so a page refresh keeps the chat."""
    visible = await get_visible_messages(db, session_id)
    if visible is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionMessages(messages=visible)


@router.get("/cancellations/{cancellation_id}", response_model=Cancellation)
async def cancellation(cancellation_id: UUID, session_id: UUID = SessionHeader, db: AsyncSession = Depends(get_db)):
    """What the cancellation page shows. Changes nothing."""
    details = await get_cancellation(db, cancellation_id, session_id)
    if details is None:
        raise HTTPException(status_code=404, detail="Cancellation request not found")
    return details


@router.post("/cancellations/{cancellation_id}/confirm", response_model=Cancellation)
async def confirm_cancellation(
    cancellation_id: UUID, answer: CancellationAnswer, session_id: UUID = SessionHeader,
    db: AsyncSession = Depends(get_db),
):
    """The "Cancel my booking" button. The only place where a booking is cancelled."""
    return await _answer_cancellation(db, cancellation_id, session_id, answer, confirmed=True)


@router.post("/cancellations/{cancellation_id}/decline", response_model=Cancellation)
async def decline_cancellation(
    cancellation_id: UUID, answer: CancellationAnswer, session_id: UUID = SessionHeader,
    db: AsyncSession = Depends(get_db),
):
    """The "Keep booking" button."""
    return await _answer_cancellation(db, cancellation_id, session_id, answer, confirmed=False)


async def _answer_cancellation(
    db: AsyncSession, cancellation_id: UUID, session_id: UUID, answer: CancellationAnswer, confirmed: bool
):
    try:
        await answer_cancellation(db, cancellation_id, session_id, confirmed, answer.expected_refund)
    except Refused as e:
        return JSONResponse(status_code=e.status_code, content={"detail": e.detail, **e.extra})
    await db.commit()
    return await get_cancellation(db, cancellation_id, session_id)
