<?php
header('Content-Type: application/json');

$TELEGRAM_BOT_TOKEN = '8510891664:AAFjPvkDkHnevSgN4NKCF2OiRSwj2d61MOI';
$TELEGRAM_CHAT_ID = '458806198';

$data = json_decode(file_get_contents('php://input'), true);
if (!$data) {
    echo json_encode(['success' => false, 'error' => 'no data']);
    exit;
}

$dateKey = $data['dateKey'] ?? '';
$timeSlot = $data['timeSlot'] ?? '';
$name = $data['name'] ?? '';
$surname = $data['surname'] ?? '';
$phone = $data['phone'] ?? '';
$social = $data['social'] ?? '';
$lang = $data['lang'] ?? 'ru';

if (empty($dateKey) || empty($timeSlot) || empty($name)) {
    echo json_encode(['success' => false, 'error' => 'missing fields']);
    exit;
}

if (empty($phone) && empty($social)) {
    echo json_encode(['success' => false, 'error' => 'no contact']);
    exit;
}

$contactLine = '';
if (!empty($phone) && !empty($social)) {
    $contactLine = "Телефон: $phone\nСоцсеть: $social";
} elseif (!empty($phone)) {
    $contactLine = "Телефон: $phone";
} else {
    $contactLine = "Соцсеть: $social";
}

$message = ($lang === 'ru') ? 
    "📅 Новая запись\nДата: $dateKey\nВремя: $timeSlot\n👤 Имя: $name\n📋 Фамилия: " . ($surname ?: '—') . "\n📞 $contactLine"
    : "📅 New booking\nDate: $dateKey\nTime: $timeSlot\n👤 Name: $name\n📋 Surname: " . ($surname ?: '—') . "\n📞 $contactLine";

$url = "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/sendMessage";
$postData = [
    'chat_id' => $TELEGRAM_CHAT_ID,
    'text' => $message,
    'parse_mode' => 'HTML'
];

$ch = curl_init($url);
curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
curl_setopt($ch, CURLOPT_POST, true);
curl_setopt($ch, CURLOPT_POSTFIELDS, $postData);
$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
curl_close($ch);

$success = ($httpCode === 200);
echo json_encode(['success' => $success]);
?>