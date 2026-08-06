# Placeholder: chat routes. Will expose POST /api/chat for conversing with the AI agent.

from fastapi import APIRouter

router = APIRouter(prefix="/chat", tags=["chat"])
