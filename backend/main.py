from dotenv import load_dotenv
load_dotenv()

import asyncio
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware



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
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "saar_ai_backend"}

from app.api.endpoints import router as api_router
app.include_router(api_router, prefix="/api")
