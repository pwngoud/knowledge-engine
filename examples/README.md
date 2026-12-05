# REST integration examples

The PHP, Java, and Node.js clients all send the same document to KnowledgeEngine.
They then run keyword search and print the document ID, matching chunks, and
source metadata as JSON. Rerunning an example with the same tenant reuses the
sample document.

Start the API from the repository root with `docker compose up -d --build --wait`.
The examples use `http://127.0.0.1:8000` by default. Set
`KNOWLEDGE_ENGINE_URL` to override the base URL. If tenant authentication is
enabled, set `KNOWLEDGE_ENGINE_API_KEY` in the client environment to a tenant
key. Each client sends it as an Authorization bearer header.

Run the commands from the repository root.

| Client | Runtime | Command |
| --- | --- | --- |
| PHP | PHP 8.4 with cURL | `php examples/php/knowledge-engine.php` |
| Java | JDK 17 or newer | `java examples/java/KnowledgeEngine.java` |
| Node.js | Node.js 22 or newer | `node examples/nodejs/knowledge-engine.mjs` |

Append `--ask` to any command to ask how long after checkout an order can be
cancelled. The JSON output then includes the model's answer and citations with
document IDs and chunk positions. The API needs an `OPENAI_API_KEY` for this
step. On a server configured without an OpenAI key, omit `--ask` to try the
ingestion and keyword search flow.
