<?php
declare(strict_types=1);
// Shared helpers for the public API. Lives OUTSIDE the web root (see docs/DEPLOY.md).

function app_env(): array {
    static $env = null;
    if ($env !== null) return $env;
    $env = [];
    $file = getenv('APP_ENV_FILE') ?: __DIR__ . '/.env';
    if (is_readable($file)) {
        foreach (file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $l) {
            $l = trim($l);
            if ($l === '' || $l[0] === '#' || strpos($l, '=') === false) continue;
            [$k, $v] = explode('=', $l, 2);
            $env[trim($k)] = trim(trim($v), "\"'");
        }
    }
    return $env;
}
function cfg(string $k, string $default = ''): string {
    $e = getenv($k);
    if ($e !== false && $e !== '') return $e;
    return app_env()[$k] ?? $default;
}
date_default_timezone_set(cfg('SITE_TZ', 'Europe/Moscow'));
const CONSENT_VERSION = 'consent-2026-12-18';

function db(): PDO {
    static $pdo = null;
    if ($pdo) return $pdo;
    $path = cfg('DB_PATH', __DIR__ . '/../../tg_psy/bookings.db');
    $pdo = new PDO('sqlite:' . $path, null, null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC]);
    $pdo->exec('PRAGMA busy_timeout=8000');
    $pdo->exec('PRAGMA foreign_keys=ON');
    return $pdo;
}
function meta(string $k, string $d = '0'): string {
    $s = db()->prepare('SELECT value FROM meta WHERE key=?'); $s->execute([$k]);
    $v = $s->fetchColumn();
    return $v === false ? $d : (string)$v;
}
function send_json(int $code, array $data): void {
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store, max-age=0');   // availability must never be served from a cache
    header('Pragma: no-cache');
    header('X-Content-Type-Options: nosniff');
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}
/** Operational log. NEVER pass personal data or tokens here. */
function log_event(string $event, array $ctx = []): void {
    $f = __DIR__ . '/data/app.log';
    if (is_file($f) && filesize($f) > 1048576) @rename($f, $f . '.1');
    @file_put_contents($f, date('c') . ' ' . $event . ' ' . json_encode($ctx, JSON_UNESCAPED_UNICODE) . "\n", FILE_APPEND | LOCK_EX);
}
function hm_to_min(string $t): int { $p = explode(':', $t); return (int)$p[0] * 60 + (int)$p[1]; }
/**
 * Slot start times of a date: working windows cut into $sm-minute slots (identical to bot/slots.py + bot/web.py).
 * Past slots of today are dropped. Booked slots are NOT removed here (callers mark them taken).
 */
function slot_times(array $windows, int $sm, string $date, DateTime $now, int $lead): array {
    $today = $now->format('Y-m-d');
    if ($date < $today) return [];
    $cutoff = (clone $now)->modify("+$lead minutes");
    if ($date < $cutoff->format('Y-m-d')) return [];
    $earliest = $date === $cutoff->format('Y-m-d') ? hm_to_min($cutoff->format('H:i')) : null;
    $out = [];
    foreach ($windows as $w) {
        $s = hm_to_min($w['start']); $e = hm_to_min($w['end']);
        for ($t = $s; $t + $sm <= $e; $t += $sm) {
            if ($earliest !== null && $t <= $earliest) continue;
            $out[$t] = sprintf('%02d:%02d', intdiv($t, 60), $t % 60);
        }
    }
    ksort($out);
    return array_values($out);
}
