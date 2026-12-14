<?php
declare(strict_types=1);
// Slots contract runner: executes app/bootstrap.php slot_times() over JSON
// fixture cases and prints name => slots JSON. Compared against the Python
// reference in tests/check_slots_contract.py (and the fixture expectations).
require __DIR__ . '/../app/bootstrap.php';

$file = $argv[1] ?? __DIR__ . '/fixtures/slots_cases.json';
$data = json_decode((string)file_get_contents($file), true);
if (!is_array($data) || !isset($data['cases'])) {
    fwrite(STDERR, "bad fixtures file\n");
    exit(2);
}
$out = [];
foreach ($data['cases'] as $case) {
    $windows = array_map(
        static fn(array $w): array => ['start' => $w['start'], 'end' => $w['end']],
        $case['windows']
    );
    $out[$case['name']] = slot_times(
        $windows,
        (int)$case['slot_minutes'],
        (string)$case['date'],
        new DateTime($case['now']),
        (int)$case['lead_minutes']
    );
}
echo json_encode($out, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT) . "\n";
