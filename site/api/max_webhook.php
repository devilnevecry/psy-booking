<?php
declare(strict_types=1);
// MAX webhook receiver (production transport for the MAX bot).
//
// MAX sends an Update object here. The bot process owns the database, so this
// endpoint only validates the shared secret and writes the raw update into a
// private spool directory outside the web root. It never logs payloads.
//
// Configure in app/.env (same values as in tg_psy/.env):
//   MAX_WEBHOOK_SECRET=<5-256 chars, [A-Za-z0-9_-]>
//   MAX_WEBHOOK_URL=https://juliaturbasova.ru/api/max_webhook.php
//   MAX_BOT_TOKEN=...
require __DIR__ . '/_boot.php';

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    http_response_code(405);
    header('Allow: POST');
    exit;
}

$secret = cfg('MAX_WEBHOOK_SECRET');
if ($secret === '') {
    log_event('max_webhook_not_configured');
    http_response_code(503);
    exit;
}
$provided = (string)($_SERVER['HTTP_X_MAX_BOT_API_SECRET'] ?? '');
if ($provided === '' || !hash_equals($secret, $provided)) {
    log_event('max_webhook_bad_secret');
    http_response_code(403);
    exit;
}

$raw = file_get_contents('php://input', false, null, 0, 262145);
if ($raw === false || $raw === '' || strlen($raw) > 262144) {
    http_response_code(413);
    exit;
}
$update = json_decode($raw, true);
if (!is_array($update) || !isset($update['update_type']) || !is_string($update['update_type'])) {
    http_response_code(400);
    exit;
}

$dir = cfg('MAX_SPOOL_DIR', dirname(__DIR__, 2) . '/tg_psy/spool/max/incoming');
if (!is_dir($dir) && !@mkdir($dir, 0700, true) && !is_dir($dir)) {
    log_event('max_webhook_spool_unavailable');
    http_response_code(500);
    exit;
}

$name = sprintf('%d-%s.json', time(), bin2hex(random_bytes(8)));
$tmp = $dir . '/.' . $name . '.tmp';
$ok = false;
$fh = @fopen($tmp, 'xb');
if ($fh !== false) {
    $ok = fwrite($fh, $raw) === strlen($raw);
    fflush($fh);
    if (function_exists('fsync')) @fsync($fh);
    fclose($fh);
    if ($ok) $ok = @rename($tmp, $dir . '/' . $name);
    if (!$ok) @unlink($tmp);
}
if (!$ok) {
    log_event('max_webhook_write_failed');
    http_response_code(500);
    exit;
}

log_event('max_webhook_queued', ['type' => $update['update_type']]);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
echo '{"ok":true}';
