import os


def get_cors_origins() -> list[str]:
    """Return allowed CORS and WebSocket origins."""
    default_origins = [
        "http://localhost:3000",
        "https://saar-ai-azure.vercel.app",
    ]
    raw_origins = os.getenv("CORS_ORIGINS")
    if raw_origins:
        env_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
        seen = set()
        merged = []
        for o in [*default_origins, *env_origins]:
            if o not in seen:
                seen.add(o)
                merged.append(o)
        return merged
    return default_origins


ALLOWED_ORIGINS = get_cors_origins()
