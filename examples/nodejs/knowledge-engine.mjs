const args = process.argv.slice(2);
if (args.length > 1 || (args.length === 1 && args[0] !== "--ask")) {
  console.error("Usage: node knowledge-engine.mjs [--ask]");
  process.exit(2);
}

const baseUrl = (process.env.KNOWLEDGE_ENGINE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
const apiKey = process.env.KNOWLEDGE_ENGINE_API_KEY;
const headers = { Accept: "application/json", "Content-Type": "application/json" };
if (apiKey) {
  headers.Authorization = `Bearer ${apiKey}`;
}

async function postJson(path, payload) {
  const response = await fetch(`${baseUrl}${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    redirect: "error",
    signal: AbortSignal.timeout(90_000),
  });
  if (!response.ok) {
    throw new Error(`POST ${path} returned HTTP ${response.status}`);
  }
  return response.json();
}

try {
  const document = await postJson("/api/v1/documents", {
    title: "Integration sample - order support",
    content: "Orders can be cancelled within 30 minutes of checkout. Contact order support to request cancellation.",
  });
  const hits = await postJson("/api/v1/documents/search", {
    query: "order cancellation",
    mode: "keyword",
    limit: 5,
  });
  const result = { document, hits };
  if (args[0] === "--ask") {
    result.answer = await postJson("/api/v1/answers", {
      question: "How long after checkout can an order be cancelled?",
    });
  }
  console.log(JSON.stringify(result, null, 2));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
