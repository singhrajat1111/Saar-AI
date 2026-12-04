# Security & Privacy Policy

## Architecture & Threat Model

- **Session Isolation:** Each browser session obtains an unguessable bearer token via `POST /api/session`. The backend hashes the token (`sha256`) to derive an `owner` ID and scopes all dataset reads, writes, downloads, reports, resets, deletions, and WebSocket channels (`saar_channel_<owner>`) to that owner. Cross-tenant requests return `404`. Server-internal fields (`owner`, `file_path`, `original_path`) are stripped from API responses via `public_dataset()`.
- **Rate Limiting & Resource Caps:** Atomic Redis rate limits (`set(..., nx=True)` + `incr`, failing closed with `503` if Redis is unreachable) on `/session`, `/upload`, `/clean`, `/reset`, `/preview`, `/download`, `/report`, `/delete`, and `/ai/explain`; `50 KB` payload cap and `ExplainRequest` enum/ownership validation on `/ai/explain`; streaming upload size cap (`MAX_UPLOAD_MB`, default `25 MB`); `.xlsx` zip-bomb checks; row/column caps (`500,000` rows / `500` columns); bounded job semaphore (`MAX_CONCURRENT_JOBS`, default `2`); and per-owner WebSocket cap (`MAX_WS_PER_OWNER=3`).
- **Persistence & Retention:** Metadata is stored in SQLite (`WAL` mode, serialized writes). Original uploads (`*.orig.*`) are kept immutable alongside the mutable working copy, and `?version=original` returns raw stored bytes. Datasets are automatically purged after `RETENTION_HOURS` (default `24`) via `asyncio.to_thread` and can be deleted immediately via `DELETE /api/datasets/{id}` or `DELETE /api/datasets` ("End session & delete my data").
- **Third-Party AI Data Sharing:** By default, only aggregate schema/statistical summaries are sent to Google Gemini or OpenAI (sample/top values are omitted unless `SEND_SAMPLE_VALUES=true`). Users can opt out per upload via `use_ai=false`, which is persisted and enforced across upload, `/clean`, `/reset`, and `/ai/explain`.

## Audit Finding Status

| ID | Severity | Status | Evidence / Verification |
|---|---|---|---|
| C1 | Critical | Closed | `test_tenant_isolation`, `test_ws_requires_token`, `test_ws_receives_only_own_events` (`redis` CI). |
| C2 | Critical | Closed | `test_explain_rate_limit_and_size`, `test_explain_requires_own_dataset_and_enums`, `test_heavy_routes_are_rate_limited`, `test_rate_limiter_returns_503_when_redis_down`. |
| H1 | High | Closed | `/upload` returns `202` + `BackgroundTasks` with `_JOBS`; `/clean` is sync `def`; `/reset` uses `_JOBS`; `/health` is `async def`. |
| H2 | High | Closed | `test_upload_too_large`, `test_zip_bomb_rejected`, `MAX_ROWS`/`MAX_COLS` limits, `.xls`/`xlrd` dropped. |
| H3 | High | Closed | `test_reports_escape_hostile_headers` (ReportLab escaping + `reportlab==5.1.3` pinned). |
| H4 | High | Closed | `test_delete_removes_data`, `test_concurrent_updates_and_retention`, `DELETE /api/datasets`, `asyncio.to_thread` purge. |
| H5 | High | Closed | `test_concurrent_updates_and_retention` (SQLite `WAL` + `BEGIN IMMEDIATE`). |
| H6 | High | Closed | `test_cleaning_keeps_original`, `test_original_download_is_byte_identical`. |
| M1 | Medium | Closed | `test_llm_hygiene_and_prompt_sanitization` (`x-goog-api-key` header, no `response.text` logging). |
| M2 | Medium | Closed | `test_no_provider_body_in_errors`, `test_stage_failure_marks_dataset_failed`, `test_unexpected_exception_not_leaked`. |
| M3 | Medium | Closed | `test_llm_hygiene_and_prompt_sanitization`, `test_upload_use_ai_opt_out`, `test_opt_out_respected_on_clean_reset_explain`. |
| M4 | Medium | Closed | `test_clean_rejects_bad_ops`, `test_explain_requires_own_dataset_and_enums`, `list(...)` copy in `CleaningAgent`. |
| M5 | Medium | Closed | `test_reports_escape_hostile_headers` (`md_escape`, `SAFE_HEADERS`). |
| M6 | Medium | Closed | `test_reports_escape_hostile_headers` (`safe_display_name`, `_disposition`). |
| M7 | Medium | Closed | Removed fake `setTimeout` replay and dummy `Feature Store Sync`. |
| M8 | Medium | Closed | `test_ws_requires_token`, `test_ws_receives_only_own_events`, `test_ws_cap_per_owner` (`MAX_WS_PER_OWNER=3`, shared Redis client). |
| L1 | Low | Closed | `test_download_neutralizes_formulas`, `test_neutralizer_keeps_numbers_blocks_formulas`. |
| L2 | Low | Closed | Restricted CORS methods/headers (`allow_credentials=False`), security headers in FastAPI and Next.js. |
| L3 | Low | Closed | Removed unused Postgres from `docker-compose.yml`, bound Redis to `127.0.0.1`, cleaned `start_commands.md`. |
| L4 | Low | Closed | Removed stray root files, ignored `.gravitas/`, restored `.env.example`, unified version `1.1.0`, added CI + tests. |
| L5 | Low | Closed | Pinned `requirements.txt`, removed unused DB/`xlrd` deps, moved `shadcn` to `devDependencies`, removed unused `@upstash/redis` from frontend. |

## Known Limitations

- **Leading-zero loss in cleaned exports:** The working copy is re-serialized by pandas during cleaning, so identifier-like columns with leading zeros (e.g., ZIP codes) can lose leading zeros in cleaned exports. Download `?version=original` to retrieve the exact uploaded bytes.
- **Per-process WebSocket cap:** `_WS_CONNS` tracks active WebSocket connections in process memory (`MAX_WS_PER_OWNER=3` per worker process), not globally across multiple backend instances.
- **Non-expiring session tokens:** `X-Session-Token` bearers do not expire server-side; users can rotate/clear their session anytime via **End session & delete my data**, and datasets auto-expire after `RETENTION_HOURS`.
- **Ephemeral storage on Render free tier:** On Render's free plan, `/tmp/saar_ai_storage` is wiped on service restart or redeploy. Persistent storage requires a paid disk or object storage.
