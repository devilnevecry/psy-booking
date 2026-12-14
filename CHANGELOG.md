# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- This changelog, recording the current production state of the project as
  the baseline for future releases.
- README: booking-flow sequence diagram and a roadmap section documenting
  known gaps (PHP tests/CI, website self-service cancellation, ICS export,
  session reminders, first release tag).
- CI workflow (`.github/workflows/ci.yml`): bot pytest suite plus `php -l`
  syntax lint for the PHP layer on every push/PR to `main`.

## Current state (documented 2026-10-23, rebuild commit `96fed0c`)

### Added

- Landing site (`site/`: HTML/CSS/vanilla JS, RU/EN i18n) with a 14-day
  booking calendar, 60-minute slots generated from the psychologist's
  working windows, cookie-consent-gated analytics, SEO basics and legal
  pages (terms, privacy, consent, cookies).
- PHP API (`site/api/`, private layer in `app/` outside the web root):
  availability, booking with idempotency keys and honeypot, rate limiting
  with HMAC-hashed IPs, and a health endpoint. Site and bot share one
  SQLite (WAL) database, so a slot cannot be booked twice through either
  channel; the DB unique index enforces this even under races.
- Telegram bot (`tg_psy/`, aiogram 3): client booking/cancellation and a
  psychologist `/admin` mode (working windows, daily schedule, booking
  cancellation, whole-day closing with per-client notifications).
  Notifications from the site are delivered through an `outbox` queue with
  backoff; personal-data retention and a single-instance `bot.lock` are
  built in. Deployment via systemd unit + watchdog (`tg_psy/deploy/`),
  documented in `docs/DEPLOY.md`; architecture in `docs/ARCHITECTURE.md`.
- Bot test suite (`tg_psy/tests/`, pytest): schema/migrations, slot math,
  double-booking protection, cancellation, outbox, idempotency, rate
  limiting and admin views.

### Known gaps (tracked in RELEASE_AUDIT.md, not yet implemented)

- No automated tests or CI for the PHP layer.
- Website-originated bookings cannot be cancelled by the client online;
  the psychologist cancels them in the bot and contacts the client manually.
- No client reminders before a session and no calendar (ICS) export yet.
