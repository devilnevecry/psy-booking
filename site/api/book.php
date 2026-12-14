<?php
declare(strict_types=1);
// Website booking is disabled on purpose. The calendar (availability.php) stays
// public, but a reservation can only be confirmed inside a bot, where the slot
// is re-checked and written to the shared database.
require __DIR__ . '/_boot.php';

if (!in_array($_SERVER['REQUEST_METHOD'] ?? '', ['POST', 'GET', 'HEAD'], true)) {
    send_json(405, ['ok' => false, 'error' => 'method']);
}
send_json(410, [
    'ok' => false,
    'error' => 'booking_moved',
    'message' => 'Website booking is disabled. Confirm the booking in the Telegram, VK or MAX bot: the selected time is re-checked there.',
]);
