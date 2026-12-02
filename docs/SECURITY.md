# Security & Privacy Policy

## Architecture & Threat Model

- **Session Isolation:** Each browser session obtains an unguessable bearer token via `POST /api/session`. The backend hashes the token (`sha256`) to derive an `owner` ID and scopes all dataset reads, writes, downloads, reports, resets, deletions, and WebSocket channels (`saar_channel_<owner>`) to that owner. Cross-tenant requests return `404`.
- **Rate Limiting & Resource Caps:** Redis-backed rate limits (`per_ip` on `/api/session`, `per_owner` on `/api/upload`, `/api/datasets/{id}/clean`, and `/api/ai/explain`), payload size cap (`50 KB` on `/api/ai/explain`), streaming upload size cap (`MAX_UPLOAD_MB`, default `25 MB`), `.xlsx` zip-bomb checks, row/column caps (`500,000` rows / `500` columns), and a bounded job semaphore (`MAX_CONCURRENT_JOBS`, default `2`).
- **Persistence & Retention:** Metadata is stored in SQLite (`WAL` mode, serialized writes). Original uploads (`*.orig.*`) are kept immutable alongside the mutable working copy. Datasets are automatically purged after `RETENTION_HOURS` (default `24`) and can be deleted immediately via `DELETE /api/datasets/{id}`.
- **Third-Party AI Data Sharing:** By default, only aggregate schema/statistical summaries are sent to Google Gemini or OpenAI (sample/top values are omitted unless `SEND_SAMPLE_VALUES=true`). Users can opt out per upload via the `use_ai` toggle, falling back to the local Python rule engine.

## Audit Finding Status

| ID | Severity | Status | Notes |
|---|---|---|---|
| C1 | Critical | Closed | Per-session bearer token (`X-Session-Token`), `owner` isolation in SQLite & WebSocket auth (`404` on cross-tenant access). |
| C2 | Critical | Closed | Redis rate limits on `/session`, `/upload`, `/clean`, `/ai/explain`; `50 KB` payload cap on `/ai/explain`. |
| H1 | High | Closed | `/upload` returns `202` + `BackgroundTasks` with `BoundedSemaphore`; `/clean` is sync `def` (threadpool). |
| H2 | High | Closed | Streaming `save_upload_capped` (`413`), `check_xlsx_zip` (`400`), row/col caps, `.xls`/`xlrd` dropped, parsed DataFrame reused. |
| H3 | High | Closed | `pdf_renderer.py` escapes untrusted text via `_e()`/`P()`; `reportlab==5.1.3` added to `requirements.txt`. |
| H4 | High | Closed | `DELETE /datasets/{id}`, `RETENTION_HOURS` startup + daily purge, UI delete button & retention notice, `render.yaml` free-tier ephemeral storage documented. |
| H5 | High | Closed | `registry.json` replaced by SQLite (`WAL` mode + `BEGIN IMMEDIATE` transactional updates). |
| H6 | High | Closed | Immutable `original_path` preserved; `POST /datasets/{id}/reset` and `?version=original` download added. |
| M1 | Medium | Closed | Gemini key moved to `x-goog-api-key` header; provider `response.text` removed from logs; `LLMAgent` delegates to `GeminiProvider`/`OpenAIProvider`. |
| M2 | Medium | Closed | Global exception handler with `request_id`; generic error messages on endpoints and CSV/Excel connectors. |
| M3 | Medium | Closed | `sanitize_for_prompt` + `<data>` delimiters; `SEND_SAMPLE_VALUES=false` default; per-upload `use_ai` opt-out toggle. |
| M4 | Medium | Closed | `CleanRequest`/`CleanOp` Pydantic validation on `/clean`; `list(...)` copy in `CleaningAgent`. |
| M5 | Medium | Closed | `md_escape()` in `markdown_renderer.py`; `SAFE_HEADERS` (`nosniff`, `CSP`, `no-store`) on all report responses. |
| M6 | Medium | Closed | `safe_display_name()` + quoted `_disposition()` for `Content-Disposition`. |
| M7 | Medium | Closed | Removed fake `setTimeout` animation in `live-timeline.tsx` (uses WS + 2s polling); removed dummy `Feature Store Sync`. |
| M8 | Medium | Closed | WebSocket origin check, token auth on connect, idle timeout, single shared Redis client in `pipeline.py`. |
| L1 | Low | Closed | `neutralize_formulas()` enabled by default on dataset download (`safe_export=true`). |
| L2 | Low | Closed | Restricted CORS methods/headers (`allow_credentials=False`); security headers on FastAPI and Next.js. |
| L3 | Low | Closed | Removed unused Postgres from `docker-compose.yml`, bound Redis to `127.0.0.1`, removed local path from `start_commands.md`. |
| L4 | Low | Closed | Removed `tatus` and duplicate root `ARCHITECTURE.*`; ignored `.gravitas/`; restored `.env.example`; unified version `1.1.0`; added `pytest` + CI. |
| L5 | Low | Closed | Pinned `requirements.txt`, removed unused DB/xlrd deps, moved `shadcn` to `devDependencies`. |
