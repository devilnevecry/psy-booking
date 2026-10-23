<?php
declare(strict_types=1);
require __DIR__ . '/_boot.php';
// For uptime monitors. ?strict=1 returns 503 when the bot loop stopped or Telegram is unreachable. No personal data.
try {
    $now = time();
    $work = $now - (int)meta('hb_work', '0'); $tg = $now - (int)meta('hb_telegram', '0');
    $o = db()->query('SELECT COUNT(*) c, MIN(created_at) m FROM outbox WHERE sent_at IS NULL')->fetch();
    $botOk = $work < 120;
    send_json(isset($_GET['strict']) && (!$botOk || $tg > 300) ? 503 : 200, [
        'db' => true, 'rev' => (int)meta('rev', '1'),
        'bot' => ['ok' => $botOk, 'loop_age_s' => $work, 'telegram_check_age_s' => $tg],
        'outbox' => ['pending' => (int)$o['c'], 'oldest_age_s' => $o['m'] ? $now - (int)$o['m'] : 0]]);
} catch (Throwable $e) { send_json(503, ['db' => false]); }
