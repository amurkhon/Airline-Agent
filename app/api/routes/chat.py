"""Chat routes: talk to the AI agent, reload a session, answer a cancellation request."""

import logging
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import run_agent
from app.api.dependencies import get_db
from app.services.booking_write_service import CancellationRefused, answer_cancellation
from app.services.cancellation_service import get_cancellation
from app.services.conversation_service import (
    add_messages, get_or_create_session, get_visible_messages, load_history,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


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
    passenger: str
    refund_amount: float
    expires_at: str


# A header, not a URL parameter: whoever has the session ID can read the chat, and URLs end up in logs.
SessionHeader = Header(..., alias="X-Session-ID")


@router.post("", response_model=ChatResponse)
async def chat(request: ChatRequest, http_request: Request, db: AsyncSession = Depends(get_db)):
    """Main chat endpoint. Sends the user message to the QanotSharq AI agent.

    The history lives on the server. The whole turn is committed at the end, so
    a failed request stores nothing.
    """
    try:
        session_id = await get_or_create_session(db, request.session_id)
        result = await run_agent(
            db=db,
            user_message=request.message,
            history=await load_history(db, session_id),
            session_id=session_id,
            # Not X-Forwarded-For, which anyone can forge. Behind a proxy, set uvicorn's --forwarded-allow-ips.
            client_ip=http_request.client.host if http_request.client else "unknown",
        )
        await add_messages(db, session_id, result["new_messages"], result["tool_results"])
        await db.commit()
    except Exception as e:
        # Log the full error server-side; never echo internal details (DB/OpenAI
        # error text, hostnames, keys in URLs) back to the client.
        logger.exception("Chat request failed")
        raise HTTPException(
            status_code=500,
            detail="The assistant is temporarily unavailable. Please try again.",
        ) from e

    return ChatResponse(
        response=result["response"],
        session_id=session_id,
        tool_calls_made=result["tool_calls_made"],
        tool_results=result["tool_results"],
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
    except CancellationRefused as e:
        content = {"detail": e.detail}
        if e.refund_amount is not None:
            content["refund_amount"] = float(e.refund_amount)
        return JSONResponse(status_code=e.status_code, content=content)
    await db.commit()
    return await get_cancellation(db, cancellation_id, session_id)
