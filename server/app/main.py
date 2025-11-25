import logging
import os
import sys
from contextlib import asynccontextmanager

#import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer
from fastapi.openapi.utils import get_openapi

from .routers import (
    sessions,
    api,
    conversations,
    analytics,
    public_shares,
    memories,
    companion_shares,
    public_companions,
    client_api,
)
from .routers.sessions import cancel_active_session_tasks
from .db import init_db, close_db



log = logging.getLogger("uvicorn.error")
logging.basicConfig(level=logging.INFO)
logging.getLogger("turn_manager").setLevel(logging.INFO)
logging.getLogger("agent").setLevel(logging.INFO)
# Silence noisy websocket frame dumps while leaving other debug logs (e.g. TTS) intact
for noisy_logger in (
    "websockets",
    "websockets.client",
    "websockets.server",
    "websockets.protocol",
    "websocket",
):
    logging.getLogger(noisy_logger).setLevel(logging.WARNING)

try:
    from loguru import logger as loguru_logger

    # Drop binary frame hexdumps while keeping other loguru DEBUG lines (e.g. TTS traces)
    loguru_logger.remove()
    loguru_logger.add(sys.stderr, level="DEBUG", filter=lambda record: "BINARY" not in record["message"])
except Exception:
    pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize database connection pool
    try:
        await init_db()
        log.info("Database initialized successfully")
    except Exception as e:
        log.error(f"Failed to initialize database: {e}")
        raise

    log.info("Application startup complete")
    try:
        yield  # ⬅️  app runs here
    finally:
        # 1) Cancel long-lived session tasks first to stop any DB work
        try:
            await cancel_active_session_tasks()
        except Exception:
            pass
        # 2) Cleanup database connections
        await close_db()
        log.info("Application shutdown complete")


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title="Emotion Machine API",
        version="0.1.0",
        description="API for building AI companions",
        routes=app.routes,
    )
    openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Enter your Clerk JWT token"
        },
        "ProjectApiKey": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "APIKey",
            "description": "Use `Authorization: Bearer <PROJECT_API_KEY>`"
        },
    }
    # Apply security to all /api routes
    for path_data in openapi_schema["paths"].values():
        for operation in path_data.values():
            if isinstance(operation, dict) and "tags" in operation:
                if "api" in operation["tags"]:
                    operation["security"] = [{"BearerAuth": []}]
                if "client-api" in operation["tags"]:
                    operation["security"] = [{"ProjectApiKey": []}]
    
    app.openapi_schema = openapi_schema
    return app.openapi_schema

app = FastAPI(
    title="Emotion Machine Service", 
    version="0.1.0",
    lifespan=lifespan
)

app.openapi = custom_openapi

def _parse_origins(env_value: str | None) -> list[str]:
    try:
        if not env_value:
            return ["*"]
        parts = [p.strip() for p in env_value.split(",")]
        return [p for p in parts if p]
    except Exception:
        return ["*"]

allow_origins = _parse_origins(os.getenv("CORS_ALLOW_ORIGINS"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions.router)
app.include_router(api.router)
app.include_router(conversations.router)
app.include_router(analytics.router)
app.include_router(public_shares.router)
app.include_router(memories.router)
app.include_router(companion_shares.router)
app.include_router(public_companions.router)
app.include_router(client_api.router)

@app.get("/healthz")
async def health():
    return {"status": "ok"}

@app.get("/api/auth/test-token")
async def test_auth_instructions():
    """Instructions for testing authenticated endpoints"""
    return {
        "message": "To test authenticated endpoints in FastAPI docs:",
        "steps": [
            "1. Go to your web client at http://localhost:3001",
            "2. Open browser developer tools (F12)",
            "3. In console, run: localStorage.getItem('clerk-db-jwt')",
            "4. Copy the JWT token (without quotes)",
            "5. Come back to this docs page",
            "6. Click the 'Authorize' button at the top",
            "7. Enter: Bearer YOUR_JWT_TOKEN",
            "8. Click 'Authorize' and close the modal",
            "9. Now you can test the /api/companions endpoint"
        ],
        "alternative": "You can also get the token from Network tab when making requests from the web client",
        "note": "The token expires, so you may need to get a fresh one if requests start failing"
    }
