"""FastAPI application entry point: app instance, middleware, routers, lifespan."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import booking, bookings, chat, flights
from app.config import settings
from app.db.database import engine, short_engine
from app.request_log import RequestLogMiddleware, setup_logging
from app.services.limit_service import LimitReached

setup_logging()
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

app.add_middleware(RequestLogMiddleware)
# Added last, so it is the outer one: a browser's OPTIONS questions end here and aren't logged.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Session-ID"],
)


@app.exception_handler(LimitReached)
async def limit_reached(_request: Request, error: LimitReached) -> JSONResponse:
    return JSONResponse(
        status_code=429, content={"detail": error.detail}, headers={"Retry-After": str(error.retry_after)}
    )


app.include_router(chat.router, prefix="/api")
app.include_router(booking.router, prefix="/api")
if settings.DEBUG:  # no access control: anyone could read every booking
    app.include_router(flights.router, prefix="/api")
    app.include_router(bookings.router, prefix="/api")


@app.get("/")
async def health_check():
    return {"status": "ok", "airline": "QanotSharq"}
