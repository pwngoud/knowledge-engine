<?php

declare(strict_types=1);

if ($argc > 2 || ($argc === 2 && $argv[1] !== '--ask')) {
    fwrite(STDERR, "Usage: php knowledge-engine.php [--ask]\n");
    exit(2);
}
if (!extension_loaded('curl')) {
    fwrite(STDERR, "Enable PHP's cURL extension to run this example.\n");
    exit(1);
}

$baseUrl = rtrim(getenv('KNOWLEDGE_ENGINE_URL') ?: 'http://127.0.0.1:8000', '/');
$apiKey = getenv('KNOWLEDGE_ENGINE_API_KEY');
$headers = ['Accept: application/json', 'Content-Type: application/json'];
if ($apiKey !== false && $apiKey !== '') {
    $headers[] = "Authorization: Bearer $apiKey";
}

function postJson(string $baseUrl, array $headers, string $path, array $payload): array
{
    $request = curl_init($baseUrl . $path);
    if ($request === false) {
        throw new RuntimeException('Could not initialize cURL');
    }
    curl_setopt_array($request, [
        CURLOPT_POST => true,
        CURLOPT_HTTPHEADER => $headers,
        CURLOPT_POSTFIELDS => json_encode($payload, JSON_THROW_ON_ERROR),
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => false,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 90,
    ]);
    $body = curl_exec($request);
    if ($body === false) {
        throw new RuntimeException("POST $path failed: " . curl_error($request));
    }
    $status = curl_getinfo($request, CURLINFO_RESPONSE_CODE);
    if ($status < 200 || $status >= 300) {
        throw new RuntimeException("POST $path returned HTTP $status");
    }
    return json_decode($body, true, flags: JSON_THROW_ON_ERROR);
}

try {
    $document = postJson($baseUrl, $headers, '/api/v1/documents', [
        'title' => 'Integration sample - order support',
        'content' => 'Orders can be cancelled within 30 minutes of checkout. Contact order support to request cancellation.',
    ]);
    $hits = postJson($baseUrl, $headers, '/api/v1/documents/search', [
        'query' => 'order cancellation',
        'mode' => 'keyword',
        'limit' => 5,
    ]);
    $result = ['document' => $document, 'hits' => $hits];
    if ($argc === 2) {
        $result['answer'] = postJson($baseUrl, $headers, '/api/v1/answers', [
            'question' => 'How long after checkout can an order be cancelled?',
        ]);
    }
    echo json_encode($result, JSON_PRETTY_PRINT | JSON_THROW_ON_ERROR), PHP_EOL;
} catch (Exception $error) {
    fwrite(STDERR, $error->getMessage() . PHP_EOL);
    exit(1);
}
