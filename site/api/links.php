<?php
declare(strict_types=1);
// Public bot links used by the website (booking buttons and the contact block).
// Only https URLs are exposed; an unset channel is simply omitted so the site
// never renders a dead button.
require __DIR__ . '/_boot.php';

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
    send_json(405, ['ok' => false, 'error' => 'method']);
}

function public_bot_url(string $value): string {
    $value = trim($value);
    if ($value === '' || strlen($value) > 300) return '';
    $parts = parse_url($value);
    if (!is_array($parts) || ($parts['scheme'] ?? '') !== 'https' || empty($parts['host'])) return '';
    return $value;
}

$links = [
    'telegram' => public_bot_url(cfg('TELEGRAM_BOT_URL', 'https://t.me/juliaturbasovabot')),
    'vk' => public_bot_url(cfg('VK_BOT_URL')),
    'max' => public_bot_url(cfg('MAX_BOT_URL')),
];

send_json(200, [
    'ok' => true,
    'telegram' => $links['telegram'],
    'vk' => $links['vk'],
    'max' => $links['max'],
]);
