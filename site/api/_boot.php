<?php
// Locates the PRIVATE app directory (must be outside the web root). Order: APP_DIR env, then common layouts.
foreach ([getenv('APP_DIR') ?: null, __DIR__ . '/../../app', __DIR__ . '/../../../app', __DIR__ . '/../../../../app'] as $d) {
    if ($d && is_file($d . '/bootstrap.php')) { require $d . '/bootstrap.php'; return; }
}
http_response_code(503); header('Content-Type: application/json'); header('Cache-Control: no-store');
echo '{"error":"misconfigured"}'; exit;
