def chunk_text(text: str, *, size: int = 1_000, overlap: int = 150) -> list[str]:
    """Split by character count so ingest is deterministic without any model."""
    if not 0 <= overlap < size:
        raise ValueError("Expected 0 <= overlap < size")

    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks
