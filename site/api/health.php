<?php
declare(strict_types=1);
require __DIR__ . '/_boot.php';
// For uptime monitors. ?strict=1 returns 503 when the bot loop stopped or Telegram is unreachable. No personal data.
try {
    $now = time();
    $work = $now - (int)meta('hb_work', '0'); $tg = $now - (int)meta('hb_telegram', '0');
    $o = db()->query('SELECT COUNT(*) c, MIN(created_at) m FROM outbox WHERE sent_at IS NULL')->fetch();
    $botOk = $work < 120;
    $age = static function (string $key) use ($now): ?int {
        $v = (int)meta($key, '0');
        return $v ? $now - $v : null;
    };
    $schedAge = $age('hb_scheduler');
    $spoolFailed = (int)db()->query("SELECT COUNT(*) FROM meta WHERE key LIKE 'spool_fail:%'")->fetchColumn();
    $strictFail = !$botOk || $tg > 300 || $schedAge === null || $schedAge > 120 || $spoolFailed > 0;
    send_json(isset($_GET['strict']) && $strictFail ? 503 : 200, [
        'db' => true, 'rev' => (int)meta('rev', '1'),
        'bot' => ['ok' => $botOk, 'loop_age_s' => $work, 'telegram_check_age_s' => $tg],
        'channels' => [
            'vk_age_s' => $age('hb_vk'),
            'max_age_s' => $age('hb_max'),
            'scheduler_age_s' => $schedAge,
            'max_spool_failed' => $spoolFailed,
        ],
        'outbox' => ['pending' => (int)$o['c'], 'oldest_age_s' => $o['m'] ? $now - (int)$o['m'] : 0]]);
} catch (Throwable $e) { send_json(503, ['db' => false]); }
