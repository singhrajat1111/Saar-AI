from dotenv import load_dotenv
load_dotenv()

import asyncio
from contextlib import asynccontextmanager
import os
import uuid

if not os.getenv("REDIS_URL"):
    raise RuntimeError(
        "REDIS_URL environment variable is required. Configure Redis before starting SAAR AI."
    )

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import structlog

logger = structlog.get_logger()



def get_cors_origins() -> list[str]:
    # Allow local dev + deployed Vercel frontend.
    # Can still be overridden/extended via CORS_ORIGINS env var.
    default_origins = [
        "http://localhost:3000",
        "https://saar-ai-azure.vercel.app",
    ]

    raw_origins = os.getenv("CORS_ORIGINS")
    if raw_origins:
        env_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
        # de-dupe while preserving order
        seen = set()
        merged = []
        for o in [*default_origins, *env_origins]:
            if o not in seen:
                seen.add(o)
                merged.append(o)
        return merged

    return default_origins

ALLOWED_ORIGINS = get_cors_origins()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.dataset_store import DatasetStore

    retention_hours = int(os.getenv("RETENTION_HOURS", "24"))
    DatasetStore.purge_older_than(retention_hours)

    async def _retention_loop():
        while True:
            await asyncio.sleep(86400)
            DatasetStore.purge_older_than(retention_hours)

    task = asyncio.create_task(_retention_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(
    title="SAAR AI Backend",
    description="Intelligence Layer for SAAR AI Platform",
    version="1.1.0",
    lifespan=lifespan,
)

# Set up CORS for Next.js frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-Session-Token"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    rid = uuid.uuid4().hex[:8]
    logger.error("unhandled_error", request_id=rid, path=request.url.path, error=repr(exc))
    return JSONResponse({"detail": "Internal error", "request_id": rid}, status_code=500)

@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "saar_ai_backend"}

from app.api.endpoints import router as api_router
app.include_router(api_router, prefix="/api")
