# Saar AI — Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.1.0] — 2026-12-01

### Security & Hardening
- Session-based tenant isolation (`X-Session-Token`), WebSocket auth/origin checks, and Redis rate limiting
- Streaming upload caps, `.xlsx` zip-bomb checks, row/column limits, and async `202` processing
- SQLite WAL persistence, immutable original dataset preservation, `DELETE`/`reset`, and 24-hour retention
- Report escaping (PDF/Markdown/HTML), `SAFE_HEADERS`, formula neutralization on export, and security headers
- LLM header-based auth, log redaction, prompt sanitization, and per-upload `use_ai` opt-out

## [0.1.0] — 2026-07-01

### Added

- Next.js project with TypeScript and Tailwind CSS v4
- shadcn/ui with button, separator, tooltip components
- Feature-oriented folder structure
- Google Colab-inspired dark theme
- Sidebar navigation with collapsible support
- Top navbar with mobile menu toggle
- App shell composing sidebar + navbar + main content
- Dashboard landing page with welcome message and empty-state card
- Navigation constants as single source of truth
- Project documentation (ROADMAP, ARCHITECTURE, DESIGN_SYSTEM, CONTRIBUTING, CHANGELOG)
- README with project overview and setup instructions
