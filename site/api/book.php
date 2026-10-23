<?php
declare(strict_types=1);
require __DIR__ . '/_boot.php';
if ($_SERVER['REQUEST_METHOD'] !== 'POST') send_json(405, ['error' => 'method']);
$raw = file_get_contents('php://input', false, null, 0, 8192);
$in = json_decode($raw ?: '', true);
if (!is_array($in)) send_json(400, ['error' => 'bad_json']);

$clean = function ($v, int $max) { return mb_substr(trim(preg_replace('/[\x00-\x1F\x7F]+/u', ' ', (string)($v ?? '')) ?? ''), 0, $max); };
$f = ['name' => $clean($in['name'] ?? '', 80), 'surname' => $clean($in['surname'] ?? '', 80),
      'phone' => $clean($in['phone'] ?? '', 30), 'social' => $clean($in['social'] ?? '', 100)];
$date = (string)($in['date'] ?? ''); $time = (string)($in['time'] ?? '');
$lang = ($in['lang'] ?? 'ru') === 'en' ? 'en' : 'ru';
$idem = (string)($in['idempotencyKey'] ?? '');
$errors = [];
if (!empty($in['website'])) send_json(200, ['ok' => true, 'status' => 'reserved', 'ref' => 'XXXXXX']); // honeypot: bots get a fake success
if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $date) || !checkdate((int)substr($date, 5, 2), (int)substr($date, 8, 2), (int)substr($date, 0, 4))) $errors['slot'] = 'invalid';
if (!preg_match('/^([01]\d|2[0-3]):[0-5]\d$/', $time)) $errors['slot'] = 'invalid';
if ($f['name'] === '' || mb_strlen($f['name']) > 80) $errors['name'] = 'required';
if (mb_strlen($f['surname']) > 80) $errors['surname'] = 'too_long';
if ($f['phone'] !== '' && (!preg_match('/^[0-9+()\-\s]{5,30}$/', $f['phone']) || strlen(preg_replace('/\D/', '', $f['phone'])) < 7)) $errors['phone'] = 'invalid';
if (mb_strlen($f['social']) > 100) $errors['social'] = 'too_long';
if ($f['phone'] === '' && $f['social'] === '') $errors['contact'] = 'required';
if (($in['consent'] ?? false) !== true) $errors['consent'] = 'required';
if (!preg_match('/^[A-Za-z0-9\-]{16,64}$/', $idem)) $errors['idempotencyKey'] = 'invalid';
if ($errors) send_json(422, ['ok' => false, 'error' => 'validation', 'fields' => $errors]);
if (($in['consentVersion'] ?? '') !== CONSENT_VERSION) send_json(409, ['ok' => false, 'error' => 'consent_outdated']);

try {
    $pdo = db();
    // Rate limit by HMAC(ip): raw IPs are not stored.
    $bucket = hash_hmac('sha256', $_SERVER['REMOTE_ADDR'] ?? '', cfg('IP_HASH_SECRET', 'change-me'));
    $win = intdiv(time(), 600);
    $pdo->prepare('INSERT OR IGNORE INTO rate_limit(bucket,window,hits) VALUES(?,?,0)')->execute([$bucket, $win]);
    $pdo->prepare('UPDATE rate_limit SET hits=hits+1 WHERE bucket=? AND window=?')->execute([$bucket, $win]);
    $q = $pdo->prepare('SELECT hits FROM rate_limit WHERE bucket=? AND window=?'); $q->execute([$bucket, $win]);
    if ((int)$q->fetchColumn() > (int)cfg('RATE_LIMIT_PER_10MIN', '8')) send_json(429, ['ok' => false, 'error' => 'rate_limited']);

    $sm = (int)meta('slot_minutes', '60') ?: 60; $lead = (int)meta('min_lead_minutes', '0');
    $chats = array_values(array_unique(array_filter(array_map('trim', explode(',', cfg('ADMIN_ID'))), static fn(string $id): bool => preg_match('/^[1-9]\d*$/', $id) === 1)));
    $pdo->exec('BEGIN IMMEDIATE');     // write lock: bookings from site and bot are strictly serialised
    try {
        $d = $pdo->prepare('SELECT ref FROM bookings WHERE idem_key=?'); $d->execute([$idem]);
        if ($dup = $d->fetchColumn()) { $pdo->exec('COMMIT'); send_json(200, ['ok' => true, 'status' => 'reserved', 'ref' => $dup, 'duplicate' => true]); }
        $w = $pdo->prepare('SELECT start, end FROM availability WHERE date=? ORDER BY start, end'); $w->execute([$date]);
        if (!in_array($time, slot_times($w->fetchAll(), $sm, $date, new DateTime('now'), $lead), true)) {
            $pdo->exec('ROLLBACK'); send_json(409, ['ok' => false, 'error' => 'slot_gone', 'rev' => (int)meta('rev', '1')]);
        }
        $alpha = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
        do { $ref = ''; for ($i = 0; $i < 6; $i++) $ref .= $alpha[random_int(0, 31)];
             $x = $pdo->prepare('SELECT 1 FROM bookings WHERE ref=?'); $x->execute([$ref]); } while ($x->fetchColumn());
        $ts = date('Y-m-d\TH:i:s');
        try {
            $pdo->prepare("INSERT INTO bookings(tg_id,date,time,status,created_at,source,client_name,client_surname,phone,social,lang,ref,idem_key,consent_version,consent_at) VALUES(NULL,?,?,'active',?,'web',?,?,?,?,?,?,?,?,?)")
                ->execute([$date, $time, $ts, $f['name'], $f['surname'] ?: null, $f['phone'] ?: null, $f['social'] ?: null, $lang, $ref, $idem, CONSENT_VERSION, $ts]);
        } catch (PDOException $e) {        // unique index idx_bookings_active_slot: slot already has an active booking (site OR Telegram)
            if ((string)$e->getCode() === '23000') { $pdo->exec('ROLLBACK'); send_json(409, ['ok' => false, 'error' => 'slot_taken', 'rev' => (int)meta('rev', '1')]); }
            throw $e;
        }
        $bid = (int)$pdo->lastInsertId();
        if ($chats) {
            $notify = $pdo->prepare('INSERT INTO outbox(booking_id,chat_id,created_at,next_attempt_at) VALUES(?,?,?,?)');
            foreach ($chats as $chat) {
                $notify->execute([$bid, $chat, time(), time()]);
            }
        }
        $pdo->exec('COMMIT');
    } catch (Throwable $e) { try { $pdo->exec('ROLLBACK'); } catch (Throwable $x) {} throw $e; }

    // The booking is durable. The bot delivers the notification to the psychologist (retried until it succeeds).
    log_event('booking_created', ['id' => $bid]);
    send_json(201, ['ok' => true, 'status' => 'reserved', 'ref' => $ref, 'rev' => (int)meta('rev', '1')]);
} catch (Throwable $e) {
    log_event('booking_error', ['type' => get_class($e)]);
    send_json(503, ['ok' => false, 'error' => 'unavailable']);
}
