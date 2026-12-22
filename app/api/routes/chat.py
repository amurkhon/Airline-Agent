"""Chat routes: POST /api/chat for conversing with the AI agent."""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import run_agent
from app.api.dependencies import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="User's message")
    session_id: str = Field(..., min_length=1, max_length=50, description="Unique session identifier")
    conversation_history: Optional[list[dict]] = Field(
        default=None, description="Previous messages in OpenAI format"
    )


class ChatResponse(BaseModel):
    response: str = Field(..., description="Agent's response text")
    session_id: str
    conversation_history: list[dict] = Field(..., description="Updated conversation history for next request")
    tool_calls_made: list[str] = Field(default_factory=list, description="Tools used in this turn")
    tool_results: list[dict] = Field(default_factory=list, description="Raw tool output data for rich UI rendering")


@router.post("", response_model=ChatResponse)
async def chat(request: ChatRequest, db: AsyncSession = Depends(get_db)):
    """Main chat endpoint. Sends the user message to the QanotSharq AI agent.

    The client is responsible for generating a unique session_id and passing
    back conversation_history from previous responses — the API is stateless.
    """
    try:
        result = await run_agent(
            db=db,
            user_message=request.message,
            conversation_history=request.conversation_history,
        )
    except Exception as e:
        # Log the full error server-side; never echo internal details (DB/OpenAI
        # error text, hostnames, keys in URLs) back to the client.
        logger.exception("Agent failed for session %s", request.session_id)
        raise HTTPException(
            status_code=500,
            detail="The assistant is temporarily unavailable. Please try again.",
        ) from e

    return ChatResponse(
        response=result["response"],
        session_id=request.session_id,
        conversation_history=result["conversation_history"],
        tool_calls_made=result["tool_calls_made"],
        tool_results=result.get("tool_results", []),
    )
