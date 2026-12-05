import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

public class KnowledgeEngine {
    public static void main(String[] args) {
        if (args.length > 1 || (args.length == 1 && !args[0].equals("--ask"))) {
            System.err.println("Usage: java KnowledgeEngine.java [--ask]");
            System.exit(2);
        }

        String baseUrl = System.getenv("KNOWLEDGE_ENGINE_URL");
        if (baseUrl == null || baseUrl.isEmpty()) {
            baseUrl = "http://127.0.0.1:8000";
        }
        baseUrl = baseUrl.replaceFirst("/+$", "");
        String apiKey = System.getenv("KNOWLEDGE_ENGINE_API_KEY");

        HttpClient client = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(5))
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();

        try {
            String document = postJson(client, baseUrl, apiKey, "/api/v1/documents", """
                    {
                      "title": "Integration sample - order support",
                      "content": "Orders can be cancelled within 30 minutes of checkout. Contact order support to request cancellation."
                    }
                    """);
            String hits = postJson(client, baseUrl, apiKey, "/api/v1/documents/search", """
                    {"query": "order cancellation", "mode": "keyword", "limit": 5}
                    """);
            // The response bodies are JSON from the API and can be printed without a JSON library.
            String result = "{\"document\":" + document + ",\"hits\":" + hits;
            if (args.length == 1) {
                String answer = postJson(client, baseUrl, apiKey, "/api/v1/answers", """
                        {"question": "How long after checkout can an order be cancelled?"}
                        """);
                result += ",\"answer\":" + answer;
            }
            System.out.println(result + "}");
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            System.err.println("Request interrupted");
            System.exit(1);
        } catch (IOException | IllegalArgumentException error) {
            System.err.println(error.getMessage());
            System.exit(1);
        }
    }

    private static String postJson(
            HttpClient client, String baseUrl, String apiKey, String path, String payload
    ) throws IOException, InterruptedException {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(baseUrl + path))
                .timeout(Duration.ofSeconds(90))
                .header("Accept", "application/json")
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(payload));
        if (apiKey != null && !apiKey.isEmpty()) {
            request.header("Authorization", "Bearer " + apiKey);
        }
        HttpResponse<String> response = client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() < 200 || response.statusCode() >= 300) {
            throw new IOException("POST " + path + " returned HTTP " + response.statusCode());
        }
        return response.body();
    }
}
