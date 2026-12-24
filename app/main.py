"""FastAPI application entry point: app instance, middleware, routers, lifespan."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.routes import booking, bookings, chat, flights
from app.config import settings
from app.db.database import engine, short_engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    logger.info("Database connected")
    yield
    await engine.dispose()
    await short_engine.dispose()


app = FastAPI(
    title="QanotSharq AI Assistant",
    description="AI-powered airline assistant for QanotSharq Airlines",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router, prefix="/api")
app.include_router(booking.router, prefix="/api")
if settings.DEBUG:  # no access control: anyone could read every booking
    app.include_router(flights.router, prefix="/api")
    app.include_router(bookings.router, prefix="/api")


@app.get("/")
async def health_check():
    return {"status": "ok", "airline": "QanotSharq"}
