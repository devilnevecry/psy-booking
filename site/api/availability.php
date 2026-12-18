<?php
declare(strict_types=1);
require __DIR__ . '/_boot.php';
if ($_SERVER['REQUEST_METHOD'] !== 'GET') send_json(405, ['error' => 'method']);
try {
    // Same data the Telegram bot works with: working windows minus active bookings from ANY source.
    $pdo = db(); $pdo->beginTransaction(); $now = new DateTime('now');
    $sm = (int)meta('slot_minutes', '60') ?: 60; $ahead = (int)meta('days_ahead', '14') ?: 14; $lead = (int)meta('min_lead_minutes', '0');
    $d0 = $now->format('Y-m-d'); $d1 = (clone $now)->modify('+' . ($ahead - 1) . ' days')->format('Y-m-d');
    $w = $pdo->prepare('SELECT date, start, end FROM availability WHERE date BETWEEN ? AND ? ORDER BY date, start, end');
    $w->execute([$d0, $d1]);
    $byDate = [];
    foreach ($w as $r) $byDate[$r['date']][] = $r;
    $b = $pdo->prepare("SELECT date, time, format FROM bookings WHERE status = 'active' AND date BETWEEN ? AND ?");
    $b->execute([$d0, $d1]);
    $booked = [];
    foreach ($b as $r) {
        $start = hm_to_min($r['time']);
        $booked[$r['date']][] = [$start, $start + ($r['format'] === 'extended' ? 80 : $sm)];
    }
    $rev = (int)meta('rev', '1');
    $pdo->commit();
    $days = [];
    $extended = [];
    foreach ($byDate as $date => $windows) {
        foreach (slot_times($windows, $sm, $date, $now, $lead) as $t) {
            $start = hm_to_min($t);
            $limit = 0;
            foreach ($windows as $window) {
                if (hm_to_min($window['start']) <= $start) {
                    $limit = max($limit, hm_to_min($window['end']));
                }
            }
            foreach ($booked[$date] ?? [] as [$from, $to]) {
                if ($to > $start) $limit = min($limit, $from);
            }
            $days[$date][] = ['t' => $t, 'free' => $start + $sm <= $limit];
            if ($start + 80 <= $limit) $extended[$date][] = $t;
        }
    }
    send_json(200, ['rev' => $rev, 'extended' => (object)$extended, 'serverTime' => $now->format('Y-m-d\TH:i:sP'), 'tz' => cfg('SITE_TZ', 'Europe/Moscow'), 'days' => (object)$days]);
} catch (Throwable $e) {
    log_event('availability_error', ['type' => get_class($e)]);
    send_json(503, ['error' => 'unavailable']);
}
