# Commands to Run the SAAR AI Application

## Overview
This document provides the commands to run each part of the SAAR AI application:
- Redis (for rate limiting and WebSocket pub/sub)
- Backend server (FastAPI/Uvicorn)
- Frontend dev server (Next.js)

## Services

### 1. Redis
Using Docker Compose (binds to `127.0.0.1:6379` only):
```bash
docker compose up -d redis
```
Or via local service:
```bash
redis-server
```

### 2. Backend Server
From the `backend/` directory:
```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers
```
For development with auto-reload:
```bash
uvicorn main:app --reload --port 8000
```

### 3. Frontend Dev Server
From the `frontend/` directory:
```bash
npm run dev
```

## Notes
- Copy `backend/.env.example` to `backend/.env` and set `REDIS_URL` (and optionally `GEMINI_API_KEY` or `OPENAI_API_KEY`).
- Dataset processing runs asynchronously via FastAPI `BackgroundTasks` with WebSocket progress updates powered by Redis pub/sub.
