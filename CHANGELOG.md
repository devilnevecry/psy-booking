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
- Synced the production server code (2026-12-14 dump) into the repository:
  multi-channel booking (Telegram + VK Long Poll + MAX webhook via a PHP
  spool), a shared channel-flow engine for VK/MAX, website booking disabled
  in favour of bot confirmation (`book.php` returns 410, bot links via
  `api/links.php`), Yandex Telemost meeting links delivered 15 minutes
  before each consultation by the scheduler, privacy retention/erasure
  across channels, `enable_two_admins.py`, and legal/site updates.
  Server secrets, databases, logs and caches from the dump were not transferred.
- Bot test suite grew from 44 to 119 tests (channels, scheduler, Telemost,
  privacy, migrations, main entry point, deep links).
- Live site screenshots (desktop/mobile) under `docs/screenshots/`, embedded
  in the README.
- Hardening pass: secret redaction in logs and stored errors, MAX spool
  failure budget with admin alert and dedup-marker pruning, unified admin
  sender in `channels.py`, config coherence checker + tests, hourly
  re-notifications for ambiguous Telemost meetings, MAX deep-link slot
  preselection (VK links cannot prefill), channel heartbeats in
  `health.php`, Dependabot for pip/GitHub Actions, and PHP smoke + slots
  contract CI jobs. Bot test suite: 137 tests.
- Feature pass: Apple-style motion on the site (scroll reveals with blur
  and stagger, word-by-word statement reveal, smooth FAQ accordion,
  portrait tilt, rotating strip phrases, parallax backgrounds, shrinking
  glass header with hover scaling, slot preselection animations),
  nearest-free-slot pill in the hero, visitor-timezone labels on slots,
  a four-question therapy-fit quiz, and pricing-card format preselection
  carried into bot deep links (`format` column). Bots gained rescheduling,
  a waitlist for taken slots with notifications via a shared outbound
  queue, 24-hour reminders, and Telegram `.ics` calendar files.
  Bot test suite: 153 tests.
- Audit-fix pass: waitlist today-slot separator bug (scheduler `T` vs DB space
  in `waitlist_due`), stale pending-reschedule cleared on start/book/menu,
  two-step cancellation (Telegram client + admin), in-bot format/tariff choice
  after time selection (channel flow + Telegram, preserved on reschedule),
  `.ics` after Telegram reschedule, privacy completion (waitlist rows deleted
  on channel erase; admin-event texts neutralised on all erase/purge paths),
  site timezone fixes (`serverTime` offset, local-time labels in hero/selected
  info), poll render signature guard with focus restore, dead-end messages for
  empty schedules + Telegram catch-all, stricter `health.php` strict mode,
  MAX deep-link format suffix, format-chip dismiss button, CI `node --check`
  plus extra PHP smoke asserts. Bot test suite: 166 tests.
- SEO pass: canonical apex redirects (www/HTTP → HTTPS 301) and HSTS + deflate
  in `.htaccess`, generated 1200×630 OG cover (`og-cover.jpg`) wired into the
  main and legal pages, FAQPage + tariff offers in JSON-LD (Person
  email/alumniOf/sameAs completed), responsive `srcset` image variants
  (750/1200 backgrounds, 420/480 portraits), legal-page favicon/theme-color
  parity, pretty-printed `sitemap.xml` with `lastmod`, and `?lang=en|ru`
  deep-link support in `app.js` (single-URL site: no hreflang; EN is indexed
  only via Google JS rendering).
- Payments pass: 50% prepayment with screenshot proof and manual admin
  approval (Telegram photo forwarding with review buttons; VK/MAX photo
  parsing), optional OCR amount hint, manual «receipt issued» step for
  Мой налог, payment state on bookings, prepayment line in the 24 h
  reminder; cancelled bookings now also cancel their Telemost meeting.
  Metrika goals (`trackGoal`: bot_click/slot_selected/format_selected/
  quiz_complete/book_click), meeting-link buttons in «Мои записи», daily
  `deploy/backup_db.py` with log rotation, and animation fixes (no floaty
  loop, pointer-fine parallax, language wave). Bot test suite: 179 tests.
- Payment/ICS refinement: slot times are shown in Moscow time only (visitor
  timezone conversion removed); real OCR (RapidOCR, onnxruntime) now reads
  payment screenshots with a pytesseract fallback and amount matching;
  booking confirmation now happens only after the verified prepayment,
  delivering the «Вы записаны» text and the `.ics` calendar file (TZID
  Europe/Moscow, e.g. `Консультация_2026-12-16_1200.ics`) in one Telegram
  message. Bot test suite: 180 tests.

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

- No functional tests for the PHP layer yet (CI runs the bot pytest suite
  plus `php -l` syntax lint only).
- Website booking is disabled (410); clients book and cancel self-service
  inside their bot (Telegram / VK / MAX).
- Telemost join links are delivered 15 minutes before sessions; there are
  no 24-hour reminders and no calendar (ICS) export yet.
